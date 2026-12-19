"""Offline tests: fake data, mocked services, no network, no spend. Run:  PYTHONUTF8=1 py -m unittest discover -s tests -v"""
import copy, json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

for _k in ("APIFY_TOKEN", "APIFY_TOKEN_POOL", "TAVILY_API_KEYS", "GOOGLE_SHEET_ID", "GOOGLE_APPLICATION_CREDENTIALS"):      # tests never see real keys
    os.environ[_k] = "FAKE-" + _k
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import common as C
import append, gates, hold, owners, qc, rows as R, scan, sop01, sop02, web
ORIG_RETRY = C.http_retry

SOP03_COLUMNS = ["Final_Record_ID", "Company_ID", "Contact_ID", "Company_Name", "Canonical_Website_URL", "Canadian_Location_Verified", "Priority_Category",
                 "Primary_Commercial_Opportunity", "Secondary_Commercial_Opportunity", "Decision_Maker_Full_Name", "Verified_Current_Designation", "Decision_Maker_Tier",
                 "Verified_Commercial_Thesis", "Employment_Validation_Status", "LinkedIn_URL", "LinkedIn_6M_Activity_Status", "LinkedIn_Channel_Status",
                 "Verified_Work_Email", "Email_Channel_Status", "Commercial_Relevance_Status", "SOP03_Final_Disposition"]

ADDR = "100 King Street West, Toronto, ON M5X 1A9, Canada"
WF = "We design, build and deploy multi-agent AI workflows into production for enterprise clients"
ABOUT = "Jane Doe, Chief Executive Officer of Acme AI, leads the company and personally sponsors every client AI deployment"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(C, "WORK", Path(self.tmp.name)); p.start(); self.addCleanup(p.stop)
        C._step_used.clear(); C._dead.clear()
        def no_net(*a, **k): raise AssertionError("test tried to use the network")
        for name in ("http", "http_retry"):
            q = mock.patch.object(C, name, side_effect=no_net); q.start(); self.addCleanup(q.stop)
        q = mock.patch("urllib.request.urlopen", side_effect=no_net); q.start(); self.addCleanup(q.stop)
        web.register_snippet("https://acme.ca/contact", f"Contact us. {ADDR}. Call us.")
        web.register_snippet("https://acme.ca/services", f"{WF}, including a governed review pipeline.")
        web.register_snippet("https://acme.ca/about", f"Our people. {ABOUT}.")

    def test_saved_snippet_with_unicode_line_separator(self):
        web.register_snippet("https://acme.ca/unicode", "First\u2028Second verified sentence")
        self.assertTrue(web.quote_verified("https://acme.ca/unicode", "Second verified sentence"))

    def test_company_site_ceo_abbreviation_confirms_employment(self):
        contact = {"Full_Name": "Jane Doe", "Exact_Current_Designation": "CEO", "claims": [
            {"kind": "employment", "tag": "VERIFIED", "url": "https://acme.ca/about"}]}
        with mock.patch.object(web, "get_page", return_value={"text": "Jane Doe CEO leads Acme AI."}):
            result = qc.employment_audit(contact, {"domain": "acme.ca"}, {}, False, 0)
        self.assertEqual(result[0], "EMP_VERIFIED")

    def test_qc_selects_person_matching_saved_employment_source(self):
        contact = {"claims": [{"kind": "employment", "url": "https://acme.ca/team"}], "li_source": "site_link", "LinkedIn_URL": "https://linkedin.com/in/jane-doe"}
        current = {"source_url": "https://acme.ca/team/", "li_source": "site_link", "li_url": "https://linkedin.com/in/jane-doe"}
        stale = {"source_url": "", "li_source": "tavily", "li_url": "https://linkedin.com/in/jane-doe"}
        self.assertIs(qc.select_person(contact, [current, stale]), current)

    def judgment01(self, **kw):
        j = {"domain": "acme.ca", "decision": "PASS_TO_SOP02", "company_name": "Acme AI Inc.", "canonical_url": "https://acme.ca", "city": "Toronto", "province": "Ontario",
             "size_note": "about 30 staff, AI engineering team", "priority": "P2", "workflow_summary": "Builds and deploys multi-agent workflows for enterprise clients.",
             "primary_opportunity": "AI Implementation Partnership", "open_questions": [], "contradictions": [],
             "claims": [{"id": "c1", "tag": "VERIFIED", "kind": "canada", "text": "Toronto office", "url": "https://acme.ca/contact", "quote": ADDR},
                        {"id": "c2", "tag": "VERIFIED", "kind": "workflow", "text": "Deploys multi-agent workflows for clients", "url": "https://acme.ca/services", "quote": WF},
                        {"id": "c3", "tag": "REASONABLE INFERENCE", "kind": "opportunity", "text": "Client deployments need governed review loops", "basis": ["c1", "c2"]}],
             "gate_basis": {"canada": ["c1"], "workflow": ["c2"], "opportunity": ["c2", "c3"]}}
        j.update(kw); return j

    def company(self):
        j = self.judgment01(); res = gates.sop01_evaluate(j); self.assertEqual(res["decision"], gates.PASS01, res)
        return sop01.company_record(j, res, "r1")

    def person(self, **kw):
        p = {"pid": "P-001", "domain": "acme.ca", "name": "Jane Doe", "title": "Chief Executive Officer", "li_url": "https://www.linkedin.com/in/jane-doe-1a2b3c",
             "li_source": "site_link", "email": "jane.doe@acme.ca", "email_basis": "site", "source_url": "https://acme.ca/about"}
        p.update(kw); return p

    def judgment02(self, **kw):
        j = {"person_id": "P-001", "decision": "PASS_TO_SOP03", "tier": "t1", "owned_workflow": "client AI deployment practice", "alignment": "sponsors the implementation partnership",
             "dtm_mechanism": "independent review and fix loops", "authority": "CEO approves pilots",
             "claims": [{"id": "e1", "tag": "VERIFIED", "kind": "employment", "text": "Jane Doe is CEO", "url": "https://acme.ca/about", "quote": ABOUT},
                        {"id": "s1", "tag": "VERIFIED", "kind": "scope", "text": "sponsors every client AI deployment", "url": "https://acme.ca/about", "quote": ABOUT},
                        {"id": "s2", "tag": "REASONABLE INFERENCE", "kind": "scope", "text": "so review loops matter to her", "basis": ["e1", "s1"]}],
             "gate_basis": {"employment": ["e1"], "scope": ["s1", "s2"]}}
        j.update(kw); return j

    def good_row(self, **kw):
        r = {"Final_Record_ID": "DTM-FINAL-001", "Company_ID": "DTM-CAN-001", "Contact_ID": "DTM-DM-001", "Company_Name": "Acme AI Inc.", "Canonical_Website_URL": "https://acme.ca",
             "Canadian_Location_Verified": "Toronto, Ontario, Canada [VERIFIED] https://acme.ca/contact", "Priority_Category": "P2", "Primary_Commercial_Opportunity": "AI Implementation Partnership",
             "Secondary_Commercial_Opportunity": "", "Decision_Maker_Full_Name": "Jane Doe", "Verified_Current_Designation": "Chief Executive Officer", "Decision_Maker_Tier": "Tier 1 Executive",
             "Verified_Commercial_Thesis": "thesis", "Employment_Validation_Status": "EMP_VERIFIED", "LinkedIn_URL": "https://www.linkedin.com/in/jane-doe-1a2b3c",
             "LinkedIn_6M_Activity_Status": "UNVERIFIED_ACTIVITY", "LinkedIn_Channel_Status": "LI_APPROVED_UNVERIFIED_ACTIVITY", "Verified_Work_Email": "jane.doe@acme.ca",
             "Email_Channel_Status": "EMAIL_CATCHALL_OR_UNVERIFIED", "Commercial_Relevance_Status": "RELEVANCE_CONFIRMED", "SOP03_Final_Disposition": "APPROVED_FINAL"}
        r.update(kw); return r


class TestMatching(Base):
    def test_accents_and_suffixes(self):
        self.assertEqual(C.norm_company("Société Générale Inc."), C.norm_company("societe generale LTD"))

    def test_non_latin_kept(self):
        self.assertEqual(C.norm_company("株式会社 テスト Ltd"), "株式会社 テスト")
        self.assertNotEqual(C.norm_company("東京テック"), C.norm_company("大阪テック"))

    def test_name_made_only_of_common_words_keeps_full_name(self):
        self.assertEqual(C.norm_company("The Group Inc"), "the group inc")

    def test_domain_with_and_without_scheme(self):
        self.assertEqual(C.domain_key("https://www.Acme.ca/about?x=1"), C.domain_key("acme.ca"))

    def test_linkedin_key_decoded_lower_no_query(self):
        self.assertEqual(C.li_key("https://ca.linkedin.com/in/Jos%C3%A9-Tremblay/?trk=x"), "josé-tremblay")
        self.assertEqual(C.li_key("https://www.linkedin.com/company/acme"), "")

    def test_same_person_requires_first_and_last(self):
        self.assertTrue(C.same_person("Jane A. Doe", "jane doe")); self.assertFalse(C.same_person("Jane", "Jane Doe"))


class TestCountryGate(Base):
    def test_canada_exact_not_substring(self):
        for ok in ("Canada", "Toronto, Ontario, Canada", "Montréal, Québec, Canada (HQ)"): self.assertTrue(C.is_canada(ok), ok)
        for bad in ("India", "Indiana", "United States", "Canadian Tire, Indiana", "", "Canada Street, Denver, USA"): self.assertFalse(C.is_canada(bad), bad)

    def test_canada_signals(self):
        self.assertEqual(gates.canada_strength(gates.find_canada_signals("Visit 100 King St W, Toronto, ON M5X 1A9")), "strong")
        self.assertEqual(gates.canada_strength(gates.find_canada_signals("We serve clients across Canada")), "weak")
        self.assertEqual(gates.canada_strength(gates.find_canada_signals("12 Main St, Denver, CO 80202. UK: W1A 1AA")), "none")


class TestEvidence(Base):
    def test_patterns(self):
        ev = scan.evidence_patterns()
        import re
        self.assertTrue(re.search(ev["p1_agentic"], "We build multi-agent systems for banks"))
        self.assertTrue(re.search(ev["p1_agentic"], "Nos agents IA automatisent le travail"))
        self.assertFalse(re.search(ev["p1_agentic"], "We love AI and innovation"))
        self.assertTrue(re.search(ev["p5_workflow"], "Our team handles invoice verification and compliance checks daily"))

    def test_auto_reject_never_approves_and_flags_hype(self):
        base = {"ok": 1, "domain": "acme.com", "canada": {"strength": "none"}, "evidence": {"p1_agentic": [1]}, "ai_words": 2}
        self.assertEqual(scan.auto_reject(base)[0], "R01-NON-CANADIAN")
        self.assertEqual(scan.auto_reject({**base, "domain": "acme.ca"})[0], "")
        self.assertEqual(scan.auto_reject({**base, "canada": {"strength": "weak"}, "evidence": {}})[0], "R02-HYPE-ONLY")
        self.assertEqual(scan.auto_reject({**base, "ok": 0})[0], "R04-INACTIVE-ENTITY")


class TestEpistemic(Base):
    def test_fabricated_quote_is_caught(self):
        j = self.judgment01(); j["claims"][1]["quote"] = "We deploy autonomous robots on the moon for every client we serve"
        self.assertTrue(any("not found" in d for d in gates.audit_claims(j["claims"], j["gate_basis"])))

    def test_real_quote_clean(self):
        j = self.judgment01(); self.assertEqual(gates.audit_claims(j["claims"], j["gate_basis"]), [])

    def test_inference_needs_two_verified_and_unsupported_cannot_carry_a_gate(self):
        j = self.judgment01(); j["claims"][2]["basis"] = ["c1"]
        self.assertTrue(any("inference needs" in d for d in gates.audit_claims(j["claims"])))
        j["claims"].append({"id": "u1", "tag": "UNSUPPORTED ASSUMPTION", "kind": "other", "text": "guess"}); j["gate_basis"]["opportunity"].append("u1")
        self.assertTrue(any("UNSUPPORTED" in d for d in gates.audit_claims(j["claims"], j["gate_basis"])))


class TestSop01(Base):
    def test_valid_company_passes(self):
        r = gates.sop01_evaluate(self.judgment01()); self.assertEqual(r["decision"], gates.PASS01); self.assertIn("[VERIFIED]", r["brief"])

    def test_never_upgrades(self):
        self.assertEqual(gates.sop01_evaluate(self.judgment01(decision="ESCALATE"))["decision"], "ESCALATE")
        self.assertEqual(gates.sop01_evaluate({"decision": "REJECT", "reject_code": "R01-NON-CANADIAN", "reason": "US only"})["decision"], "REJECT")

    def test_unverified_canada_escalates(self):
        j = self.judgment01(); j["claims"][0]["quote"] = "Our office is at 1 Wall Street, Toronto, ON M5X 1A9, Canada"
        r = gates.sop01_evaluate(j); self.assertEqual(r["decision"], "ESCALATE"); self.assertTrue(any("CANADA" in d for d in r["defects"]))

    def test_buzzword_only_workflow_escalates(self):
        web.register_snippet("https://acme.ca/services", "We are an innovative leader in artificial intelligence and digital transformation")
        j = self.judgment01(); j["claims"][1]["quote"] = "We are an innovative leader in artificial intelligence and digital transformation"
        self.assertTrue(any("buzzwords" in d for d in gates.sop01_evaluate(j)["defects"]))

    def test_open_questions_trigger_one_correction_then_human(self):
        j = self.judgment01(open_questions=["is the entity still active?"])
        self.assertEqual(gates.sop01_evaluate(j)["decision"], "NEEDS_CORRECTION")
        self.assertEqual(gates.sop01_evaluate({**j, "correction_done": True})["decision"], "ESCALATE")

    def test_province_must_be_canadian(self):
        self.assertEqual(gates.sop01_evaluate(self.judgment01(province="Texas"))["decision"], "ESCALATE")


class TestSop02(Base):
    def test_tier_matching(self):
        self.assertEqual(gates.match_tiers("Founder & CEO"), ["t1"])
        self.assertEqual(gates.match_tiers("Head of AI Engineering"), ["t2"])      # not t3's "Head of Engineering"
        self.assertEqual(gates.match_tiers("VP, Engineering"), ["t3"])
        self.assertEqual(gates.classify_title("Software Engineer")[0], "wrong_role")
        self.assertEqual(gates.classify_title("Sales Director")[0], "wrong_role")
        self.assertEqual(gates.classify_title("President")[0], "tier")      # user-approved 2026-12-18: President/Owner/MD are tier 1
        self.assertEqual(gates.classify_title("Product Owner")[0], "unlisted_senior")
        self.assertEqual(gates.match_tiers("Cofondatrice et PDG"), ["t1"])              # French same-title synonyms (Canada is bilingual)
        self.assertEqual(gates.match_tiers("Chef de la technologie"), ["t1"])
        self.assertIn("Chef de la direction", {f["title"] for f in owners.extract_people("Marie Tremblay, Chef de la direction chez Acme")})

    def test_valid_contact_passes_and_channels_are_computed(self):
        r = gates.sop02_evaluate(self.judgment02(), self.person(), self.company(), [])
        self.assertEqual(r["decision"], gates.PASS02, r); self.assertEqual((r["linkedin_eligibility"], r["email_candidate"]), ("LINKEDIN_ELIGIBLE", "EMAIL_CANDIDATE_FOUND"))

    def test_title_only_responsibility_is_not_enough(self):
        j = self.judgment02(); web.register_snippet("https://acme.ca/team", "Jane Doe Chief Executive Officer"); j["claims"][1].update(url="https://acme.ca/team", quote="Jane Doe Chief Executive Officer")
        self.assertNotEqual(gates.sop02_evaluate(j, self.person(), self.company(), [])["decision"], gates.PASS02)

    def test_missing_channel_gets_one_correction_then_rejected(self):
        p = self.person(li_url="", email=""); j = self.judgment02()
        self.assertEqual(gates.sop02_evaluate(j, p, self.company(), [])["decision"], "NEEDS_CORRECTION")
        r = gates.sop02_evaluate({**j, "correction_done": True}, p, self.company(), []); self.assertEqual((r["decision"], r["reject_code"]), ("REJECT", "R02-NO-CONTACT-PATH"))

    def test_one_missing_channel_never_disqualifies(self):
        self.assertEqual(gates.sop02_evaluate(self.judgment02(), self.person(email=""), self.company(), [])["decision"], gates.PASS02)
        self.assertEqual(gates.sop02_evaluate(self.judgment02(), self.person(li_url=""), self.company(), [])["decision"], gates.PASS02)

    def test_freemail_is_not_a_candidate(self):
        self.assertEqual(gates.email_candidate("jane@gmail.com", "acme.ca"), "EMAIL_UNAVAILABLE")
        self.assertEqual(gates.email_candidate("jane@other.com", "acme.ca"), "EMAIL_UNAVAILABLE")

    def test_second_decision_maker_needs_dual_track_evidence(self):
        taken = [{"pid": "P-009", "domain": "acme.ca"}]
        self.assertEqual(gates.sop02_evaluate(self.judgment02(), self.person(), self.company(), taken)["decision"], "ESCALATE")
        j = self.judgment02(dual_track=True, dual_track_reason="separate client-delivery alliance motion")
        self.assertEqual(gates.sop02_evaluate(j, self.person(), self.company(), taken)["decision"], gates.PASS02)

    def test_misaligned_tier_rejected(self):
        c = self.company(); c["Priority_Category"] = "P1"; p = self.person(title="Head of Finance")
        r = gates.sop02_evaluate(self.judgment02(tier="t5"), p, c, []); self.assertEqual((r["decision"], r["reject_code"]), ("REJECT", "R02-WRONG-ROLE"))

    def test_activity_not_observed_downgrades_but_stays_eligible(self):
        r = gates.sop02_evaluate(self.judgment02(linkedin_activity="CONFIRMED_ACTIVE_6M"), self.person(), self.company(), [])
        self.assertEqual(r["linkedin_activity"], "UNVERIFIED_ACTIVITY"); self.assertEqual(r["decision"], gates.PASS02)

    def test_extract_people_and_slug(self):
        found = owners.extract_people("Meet the team. Jane Doe, Chief Executive Officer. Our Team Founder. CTO - Marc-André Tremblay")
        names = {f["name"] for f in found}; self.assertIn("Jane Doe", names); self.assertNotIn("Our Team", names)
        self.assertTrue(owners.slug_matches("jane-doe-1a2b3c", "Jane Doe")); self.assertFalse(owners.slug_matches("jane-smith", "Jane Doe"))


class TestSop03Matrix(Base):
    def test_matrix_matches_sop(self):
        A, U, V, K, I = "LI_APPROVED_ACTIVE_6M", "LI_APPROVED_UNVERIFIED_ACTIVITY", "EMAIL_VERIFIED_VALID", "EMAIL_CATCHALL_OR_UNVERIFIED", "EMAIL_INVALID_OR_MISSING"
        self.assertEqual(gates.channel_disposition(A, V)[0], "APPROVED_FINAL"); self.assertEqual(gates.channel_disposition(U, K)[0], "APPROVED_FINAL")
        self.assertEqual(gates.channel_disposition(U, I), ("APPROVED_FINAL", "LinkedIn-Only Eligible")); self.assertEqual(gates.channel_disposition("LI_NOT_ELIGIBLE", V), ("APPROVED_FINAL", "Email-Only Eligible"))
        self.assertEqual(gates.channel_disposition("LI_NOT_ELIGIBLE", K)[0], "ESCALATE_HUMAN_QC"); self.assertEqual(gates.channel_disposition("LI_NOT_ELIGIBLE", I), ("REJECT_FINAL", "R03-NO-VERIFIED-CHANNEL"))

    def test_final_disposition_needs_employment_and_relevance(self):
        U, K = "LI_APPROVED_UNVERIFIED_ACTIVITY", "EMAIL_CATCHALL_OR_UNVERIFIED"
        self.assertEqual(gates.final_disposition("EMP_VERIFIED", "RELEVANCE_CONFIRMED", U, K)[0], "APPROVED_FINAL")
        self.assertEqual(gates.final_disposition("EMP_DISCREPANCY", "RELEVANCE_CONFIRMED", U, K)[0], "ESCALATE_HUMAN_QC")
        self.assertEqual(gates.final_disposition("EMP_INVALID", "RELEVANCE_CONFIRMED", U, K), ("REJECT_FINAL", "R03-EMPLOYMENT-INVALID"))
        self.assertEqual(gates.final_disposition("EMP_VERIFIED", "RELEVANCE_WEAK_OR_UNSUPPORTED", U, K)[0], "ESCALATE_HUMAN_QC")
        self.assertEqual(gates.final_disposition("EMP_VERIFIED", "RELEVANCE_CONFIRMED", "LI_NOT_ELIGIBLE", K, email_published_on_site=True)[0], "APPROVED_FINAL")

    def test_mx_lookup_failure_is_unknown_not_invalid(self):
        with mock.patch.object(C, "http", side_effect=OSError("offline")): self.assertIsNone(qc.mx_ok("acme.ca"))
        with mock.patch.object(C, "http", return_value={"Answer": [{"type": 15}]}): self.assertTrue(qc.mx_ok("acme.ca"))
        with mock.patch.object(C, "http", return_value={"Status": 3}): self.assertFalse(qc.mx_ok("nomx.example"))


class TestRows(Base):
    def test_column_order_is_the_sop03_schema(self):
        self.assertEqual(R.columns(), SOP03_COLUMNS)

    def test_good_row_passes_and_extras_never_in_sheet_columns(self):
        self.assertIsNone(R.row_gate(self.good_row(), [])); self.assertFalse(set(R.EXTRA) & set(R.columns()))

    def test_gate_rejections(self):
        g = self.good_row
        self.assertIn("LinkedIn", R.row_gate(g(LinkedIn_URL="https://www.linkedin.com/company/acme"), []))
        self.assertIn("freemail", R.row_gate(g(Verified_Work_Email="jane@gmail.com"), []))
        self.assertIn("not APPROVED_FINAL", R.row_gate(g(SOP03_Final_Disposition="ESCALATE_HUMAN_QC"), []))
        self.assertIn("Canadian location", R.row_gate(g(Canadian_Location_Verified="Austin, Texas, USA [VERIFIED] https://x.com"), []))
        self.assertIn("catch-all", R.row_gate(g(LinkedIn_Channel_Status="LI_NOT_ELIGIBLE", LinkedIn_URL="", LinkedIn_6M_Activity_Status=""), []))
        self.assertIsNone(R.row_gate(g(LinkedIn_Channel_Status="LI_NOT_ELIGIBLE", LinkedIn_URL="", LinkedIn_6M_Activity_Status="", _email_published="True"), []))
        self.assertIn("no verified channel", R.row_gate(g(LinkedIn_Channel_Status="LI_NOT_ELIGIBLE", LinkedIn_URL="", Email_Channel_Status="EMAIL_INVALID_OR_MISSING", Verified_Work_Email=""), []))

    def test_duplicates_and_company_cap(self):
        base = self.good_row()
        self.assertIn("already", R.row_gate(base, [base]))
        other = self.good_row(Final_Record_ID="DTM-FINAL-002", Decision_Maker_Full_Name="Marc Roy", LinkedIn_URL="https://www.linkedin.com/in/marc-roy", Verified_Work_Email="marc@acme.ca")
        self.assertIn("cap 1", R.row_gate(other, [base]))                                           # max 1 per company
        self.assertIsNone(R.row_gate({**other, "_dual_track": "True"}, [base]))                      # dual-track allows 2
        self.assertIn("duplicate LinkedIn", R.row_gate(self.good_row(Final_Record_ID="DTM-FINAL-003", Company_Name="Other Co", Canonical_Website_URL="https://other.ca", Verified_Work_Email="j@other.ca"), [base]))


class TestSpendCaps(Base):
    def test_apify_refuses_run_over_budget_and_saves_run_id_before_polling(self):
        with self.assertRaises(C.BudgetError): C.reserve_spend("a", "RUNX", 1000.0)               # far above any configured cap
        calls = []

        def fake(method, url, headers=None, body=None, timeout=60):
            calls.append((method, url))
            if method == "POST": return {"data": {"id": "RUN1", "defaultDatasetId": "D1"}}
            raise ConnectionError("network drop while polling")
        with mock.patch.object(C, "http", side_effect=fake), mock.patch.object(C, "http_retry", ORIG_RETRY), mock.patch.object(C.time, "sleep"), mock.patch.object(C, "best_token", return_value=("tok", 9)):
            with self.assertRaises(ConnectionError): C.apify_run("compass~crawler-google-places", {}, 1.0)
        self.assertTrue(any("maxTotalChargeUsd=1.0000" in u for _, u in calls))
        self.assertEqual([r["run"] for r in C.read_jsonl(C.WORK / "apify_runs.jsonl")], ["RUN1"])   # saved before polling: no double payment
        self.assertEqual(C.spent_total(), 1.0)                                                       # unfinished run counts its ceiling
        with self.assertRaises(C.BudgetError): C.apify_run("x", {}, 4.5)                             # 1.0 reserved + 4.5 > 5

    def test_paid_run_needs_a_cap(self):
        with self.assertRaises(C.BudgetError): C.apify_run("x", {}, None)

    def test_tavily_cap_refusal(self):
        with mock.patch.dict(os.environ, {"TAVILY_CREDIT_CAP": "2"}):
            self.assertTrue(C.tavily_take()); self.assertTrue(C.tavily_take()); self.assertFalse(C.tavily_take())
            self.assertEqual(C.tavily_used(), 2)
            with self.assertRaises(C.BudgetError): C.tavily_call("q")

    def test_effective_cap_is_the_smaller_of_env_and_config(self):
        with mock.patch.dict(os.environ, {"APIFY_BUDGET_USD": "99999", "TAVILY_CREDIT_CAP": "99999"}):
            self.assertEqual((C.apify_cap(), C.tavily_cap()), (C.cfg()["budget"]["apify_usd"], C.cfg()["budget"]["tavily_credits"]))


class FakeSheet:
    def __init__(self, header): self.header, self.rows, self.writes, self.formats = header, [], 0, 0
    def tab_titles(self, token=None): return [C.cfg()["sheet"]["tab"]]
    def read(self, tab, token=None): return (self.header, [dict(zip(self.header, r)) for r in self.rows]) if self.header else ([], [])
    def sheets(self, method, path, payload=None, token=None):
        if method == "POST" and ":append" in path: self.rows += [list(v) for v in payload["values"]]; self.writes += 1; return {}
        if method == "POST" and path == ":batchUpdate": self.formats += len(payload["requests"]); return {}
        if method == "GET": return {"sheets": [{"properties": {"sheetId": 7, "title": C.cfg()["sheet"]["tab"]}}]}
        return {}


class TestAppend(Base):
    def run_append(self, fake, n, confirm=True):
        with mock.patch.object(C, "sheets_token", return_value="t"), mock.patch.object(C, "tab_titles", fake.tab_titles), \
                mock.patch.object(C, "read_column_range", fake.read), mock.patch.object(C, "sheets", fake.sheets):
            append.run(n, confirm)

    def test_append_respects_reordered_sheet_headers(self):
        headers = list(R.columns()); headers[3], headers[10] = headers[10], headers[3]
        fake = FakeSheet(headers)
        row = R.to_row(self.good_row())
        C.write_csv(C.WORK / "held.csv", [row], R.held_columns())
        self.run_append(fake, 1)
        self.assertEqual(dict(zip(headers, fake.rows[0])), {key: row[key] for key in headers})

    def test_append_once_then_refuse_a_second_time_and_never_touch_other_rows(self):
        fake = FakeSheet(R.columns()); fake.rows = [["existing"] + [""] * (len(R.columns()) - 1)]                 # a pre-existing row we did not add
        C.write_csv(C.WORK / "held.csv", [R.to_row(self.good_row())], R.held_columns())
        self.run_append(fake, 5, confirm=False); self.assertEqual(fake.writes, 0)                                  # dry run writes nothing
        self.run_append(fake, 5); self.assertEqual((fake.writes, len(fake.rows), fake.formats), (1, 2, 1))
        self.assertEqual(fake.rows[0][0], "existing"); self.assertEqual(C.read_csv(C.WORK / "held.csv"), [])      # removed from held
        self.assertEqual(len(list((C.WORK / "appended").glob("append1_*.csv"))), 1)
        C.write_csv(C.WORK / "held.csv", [R.to_row(self.good_row())], R.held_columns())                          # same record put back by mistake
        self.run_append(fake, 5); self.assertEqual((fake.writes, len(fake.rows)), (1, 2))                          # refused: already appended

    def test_header_mismatch_and_empty_tab_stop(self):
        C.write_csv(C.WORK / "held.csv", [R.to_row(self.good_row())], R.held_columns())
        with self.assertRaises(SystemExit): self.run_append(FakeSheet(["name", "company"]), 1)
        with self.assertRaises(SystemExit): self.run_append(FakeSheet([]), 1)                                      # empty tab: never writes a header unasked

    def test_hold_applies_gate_and_skips_archived(self):
        rec = {**self.good_row(), "_code": "", "_note": "LinkedIn + Catch-All Email"}
        C.write_jsonl(C.WORK / "final.jsonl", [rec, {**rec, "Final_Record_ID": "DTM-FINAL-002", "Decision_Maker_Full_Name": "Marc Roy",
                                                      "LinkedIn_URL": "https://www.linkedin.com/in/marc-roy", "Verified_Work_Email": "marc.roy@acme.ca"}])
        with mock.patch.object(hold, "sheet_rows", return_value=[]): hold.run("r1")
        held = C.read_csv(C.WORK / "held.csv"); self.assertEqual(len(held), 1)                                    # 2nd is a second contact at the same company (cap 1)
        self.assertTrue(any("cap 1" in r["reason"] for r in C.read_csv(C.WORK / "rounds" / "r1" / "rejects.csv")))


PAGES = {
    "https://acme.ca": '<html><body><a href="/services">Services</a> <a href="/about">About us</a> <a href="/contact">Contact</a><p>Acme AI builds software.</p></body></html>',
    "https://acme.ca/services": f"<html><body><p>{WF}, including a governed review pipeline.</p></body></html>",
    "https://acme.ca/about": f'<html><body><h2>Leadership</h2><div>Leadership {ABOUT}.</div><a href="https://www.linkedin.com/in/jane-doe-1a2b3c">Jane Doe</a> <a href="mailto:jane.doe@acme.ca">mail</a></body></html>',
    "https://acme.ca/contact": f"<html><body><p>{ADDR}</p></body></html>",
}


class TestEndToEndOffline(Base):
    """scan -> SOP 01 -> owners(site) -> SOP 02 -> SOP 03 qc -> hold, on a fake site. Nothing leaves the process."""

    def fake_fetch(self, url):
        raw = PAGES.get(url) or PAGES.get(url.rstrip("/"))
        if not raw: return {"url": url, "final": "", "status": 0, "text": "", "links": {}, "emails": []}
        return {"url": url, "final": url, "status": 200, "text": web.html_text(raw), "links": web.html_links(raw, url), "emails": sorted(set(web.EMAIL_RX.findall(raw)))}

    def test_whole_flow(self):
        with mock.patch.object(web, "_fetch", self.fake_fetch):
            C.write_jsonl(C.round_dir("t1") / "candidates.jsonl", [{"domain": "acme.ca", "title": "Acme AI", "website": "https://acme.ca", "source": "maps"}])
            scan.run("t1")
            d = C.read_jsonl(C.round_dir("t1") / "scan.jsonl")[0]
            self.assertEqual((d["ok"], d["canada"]["strength"], d["auto_code"]), (1, "strong", "")); self.assertIn("p1_agentic", d["evidence"])
            self.assertIn("acme.ca", open(scan.review01("t1"), encoding="utf-8").read())
            jp = Path(self.tmp.name) / "j1.json"; jp.write_text(json.dumps([self.judgment01()]), encoding="utf-8")
            sop01.run("t1", jp); self.assertEqual(len(C.read_jsonl(C.WORK / "companies.jsonl")), 1)
            owners.run("t1", "site")
            people = C.read_jsonl(C.round_dir("t1") / "people.jsonl"); self.assertEqual([(p["name"], p["title"], p["li_source"], p["email"]) for p in people],
                                                                                         [("Jane Doe", "Chief Executive Officer", "site_link", "jane.doe@acme.ca")])
            jp2 = Path(self.tmp.name) / "j2.json"; jp2.write_text(json.dumps([self.judgment02(person_id=people[0]["pid"])]), encoding="utf-8")
            sop02.run("t1", jp2); self.assertEqual(len(C.read_jsonl(C.WORK / "contacts.jsonl")), 1)
            with mock.patch.object(C, "http", return_value={"Answer": [{"type": 15}]}):
                qc.run("t1", credits=0)
            fin = C.read_jsonl(C.WORK / "final.jsonl")[0]
            self.assertEqual((fin["SOP03_Final_Disposition"], fin["Employment_Validation_Status"], fin["LinkedIn_Channel_Status"], fin["Email_Channel_Status"]),
                             ("APPROVED_FINAL", "EMP_VERIFIED", "LI_APPROVED_UNVERIFIED_ACTIVITY", "EMAIL_CATCHALL_OR_UNVERIFIED"), fin.get("_defects"))
            with mock.patch.object(hold, "sheet_rows", return_value=[]): hold.run("t1")
            held = C.read_csv(C.WORK / "held.csv"); self.assertEqual(len(held), 1); self.assertEqual(list(held[0])[:len(R.columns())], SOP03_COLUMNS)
            self.assertTrue(held[0]["Final_Record_ID"].startswith("DTM-FINAL-"))

    def test_fabricated_quote_cannot_reach_the_sheet(self):
        with mock.patch.object(web, "_fetch", self.fake_fetch):
            web.get_page("https://acme.ca/services")
            j = self.judgment01(); j["claims"][1]["quote"] = "We run a nuclear-grade autonomous drone fleet for every Fortune 500 client"
            self.assertNotEqual(gates.sop01_evaluate(j)["decision"], gates.PASS01)


class TestNoHardcoding(unittest.TestCase):
    def test_pipeline_has_no_secrets_or_sheet_ids(self):
        src = "".join(p.read_text(encoding="utf-8") for p in (Path(__file__).resolve().parent.parent / "pipeline").glob("*.py"))
        self.assertNotIn("187gHFkQ", src); self.assertNotIn("apify_api_", src); self.assertNotIn("tvly-", src)


if __name__ == "__main__":
    unittest.main()
