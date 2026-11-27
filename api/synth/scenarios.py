"""Demo scenarios, the 25-vendor evaluation set, seed vendors and registry tweaks (data only).

Every scenario plants exactly one defect (or none) so that the later rule checks produce
exactly the issue codes in `GROUND_TRUTH` (= PLAN.md "Evaluation set"). Identifiers are
literal, checksum-valid values (generated once with `synth.ids` from seed 20261127) unless a
scenario deliberately breaks one. All document dates are relative to `BUILD_DATE`.

Uniqueness rules the data keeps (asserted in tests/test_scenarios.py): no two vendors share
a bank account, PAN, GSTIN, signatory, phone, address or company e-mail domain, except the
planted links (E1 -> Apex bank account, V17 -> Lotus phone, V18 + three seeds ->
registered-agent office). No vendor name or signatory scores >= 85 against the watchlist,
except V09 (exact entity) and V10 (near-match individual).
"""
from datetime import date, timedelta

from synth.vendors import DocSpec, SeedIdentifiers, SeedVendor, VendorSpec
from vte.models import DocType

BUILD_DATE = date(2026, 11, 27)
SEED = 20261127

GST = DocType.GST_CERTIFICATE
PAN = DocType.PAN_CARD
BANK = DocType.BANK_PROOF
ADDR = DocType.ADDRESS_PROOF
VAT = DocType.VAT_CERTIFICATE

FRESH = BUILD_DATE - timedelta(days=20)  # address proofs: well inside the 90-day window
RECENT = BUILD_DATE - timedelta(days=35)  # bank letters / cheques / statements

DEMO_IDS = ["HP", "E1", "E2A", "E2B", "E3", "E4"]

# Registered-agent office used by three seed vendors and V18 (not a fraud signal).
REGISTERED_AGENT_ADDRESS = (
    "Office 1204, Trade Centre, Bandra Kurla Complex, Mumbai, Maharashtra", "400051")
FREE_MAIL_DOMAINS = ["gmail.com", "yahoo.com", "yahoo.co.in", "outlook.com", "hotmail.com",
                     "rediffmail.com", "icloud.com", "proton.me"]

# Watchlist entries the eval set targets (refs into vte/data/watchlist).
WATCHLIST_PICKS = {
    "V09": "CDe.004",      # UN entity "CONGOMET TRADING HOUSE" - vendor legal name, exact
    "V10": "MHA-IND-18",   # MHA UAPA individual "Firdous Ahmad Bhat" - signatory near-match
}

# Apex Global Traders' bank account (REJECTED seed) - E1 reuses it.
APEX_IFSC = "BCBL0FEJ1Z4"
APEX_ACCOUNT = "355768444417"
LOTUS_PHONE = "+91 98111 40562"  # APPROVED seed - V17 reuses it

SCENARIOS: dict[str, VendorSpec] = {
    # -- demo scenarios ------------------------------------------------------------------
    "HP": VendorSpec(
        company_name="Sahyadri Spices", legal_name="Sahyadri Spices Private Limited",
        trade_name="Sahyadri Spices", country="IN",
        pan="BSICS4822J", gstin="27BSICS4822J1Z1",
        bank_account="23097200789", ifsc="KMBL0ZPRFK3",
        account_holder_name="Sahyadri Spices Private Limited",
        address="Gat No 112, Chakan MIDC Phase 2, Pune, Maharashtra", pincode="410501",
        phone="+91 98220 41736", email="accounts@sahyadrispices.example",
        signatory_name="Vikram Deshpande",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2019, 4, 16), layout=0,
                    filename="GST_Certificate.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2018, 2, 9), layout=0, fmt="png",
                    filename="pan_scan.png"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=0, filename="cancelled_cheque.pdf"),
            DocSpec(doc_type=ADDR, issued_on=FRESH, layout=0, filename="electricity_bill.pdf"),
        ],
    ),
    "E1": VendorSpec(  # clean on paper; bank account belongs to REJECTED Apex Global Traders
        company_name="Meridian Polymers", legal_name="Meridian Polymers Pvt Ltd",
        trade_name="Meridian Polymers", country="IN",
        pan="XUVCM8470Q", gstin="24XUVCM8470Q1ZK",
        bank_account=APEX_ACCOUNT, ifsc=APEX_IFSC,
        account_holder_name="Meridian Polymers Pvt Ltd",
        address="Plot 18, GIDC Estate, Vatva, Ahmedabad, Gujarat", pincode="382445",
        phone="+91 97240 18852", email="finance@meridianpolymers.example",
        signatory_name="Hetal Parikh",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2021, 8, 3), layout=1,
                    filename="GSTIN_REG06.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2021, 6, 21), layout=1, filename="PAN.pdf"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=1, filename="bank_letter.pdf"),
            DocSpec(doc_type=ADDR, issued_on=FRESH, layout=2, fmt="png",
                    filename="scan_0012.png"),
        ],
    ),
    "E2A": VendorSpec(  # form says "Pvt Ltd", documents and registry say "PRIVATE LIMITED"
        company_name="Sharma Traders", legal_name="Sharma Traders Pvt Ltd",
        trade_name="Sharma Traders", country="IN",
        pan="BPZCS3826I", gstin="07BPZCS3826I1ZS",
        bank_account="488141251729", ifsc="DCOB0JR06I3",
        account_holder_name="Sharma Traders Pvt Ltd",
        address="Shop 14, Naya Bazar, Chandni Chowk, New Delhi, Delhi", pincode="110006",
        phone="+91 98110 27364", email="sharmatraders.delhi@gmail.com",
        signatory_name="Rajesh Kumar Sharma",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2018, 11, 5), layout=2,
                    values={"legal_name": "SHARMA TRADERS PRIVATE LIMITED"},
                    filename="gst cert sharma traders.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2017, 3, 14), layout=1, fmt="png",
                    values={"name": "SHARMA TRADERS PRIVATE LIMITED"},
                    filename="IMG_20261103_114502.png"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=2,
                    values={"account_holder_name": "SHARMA TRADERS PRIVATE LIMITED"},
                    filename="statement_oct.pdf"),
            DocSpec(doc_type=ADDR, issued_on=FRESH, layout=1,
                    values={"name": "SHARMA TRADERS PRIVATE LIMITED"},
                    filename="rent_agreement.pdf"),
        ],
    ),
    "E2B": VendorSpec(  # bank account held by the director personally
        company_name="Verma Packaging", legal_name="Verma Packaging Pvt Ltd",
        trade_name="Verma Packaging", country="IN",
        pan="CCACV9043I", gstin="09CCACV9043I1ZV",
        bank_account="1788742634115", ifsc="SUBK0V2QPAF",
        account_holder_name="Anil Kumar Verma",
        address="B 42, Sector 63, Noida, Uttar Pradesh", pincode="201301",
        phone="+91 99580 31427", email="accounts@vermapackaging.example",
        signatory_name="Anil Kumar Verma",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2020, 1, 22), layout=0,
                    filename="GST_REG06_Verma.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2019, 12, 2), layout=2, filename="pan_card.pdf"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=0, filename="cheque.pdf"),
            DocSpec(doc_type=ADDR, issued_on=FRESH, layout=2, filename="broadband_bill.pdf"),
        ],
    ),
    "E3": VendorSpec(  # never uploaded the address proof; sends it via the portal (E3_REPLY)
        company_name="Coastal Marine Supplies", legal_name="Coastal Marine Supplies Pvt Ltd",
        trade_name="Coastal Marine Supplies", country="IN",
        pan="BWWCC9409C", gstin="32BWWCC9409C1ZA",
        bank_account="40704492664184", ifsc="DCOB0LD9OER",
        account_holder_name="Coastal Marine Supplies Pvt Ltd",
        address="Door 41/2207, Willingdon Island, Kochi, Kerala", pincode="682003",
        phone="+91 94470 52813", email="ops@coastalmarine.example",
        signatory_name="Thomas Varghese",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2019, 9, 30), layout=1,
                    filename="gst_registration.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2016, 7, 11), layout=0, fmt="png",
                    filename="PAN_front.png"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=1,
                    filename="bank_confirmation.pdf"),
            DocSpec(doc_type=ADDR, issued_on=FRESH, omit=True),
        ],
    ),
    "E4": VendorSpec(  # real business's trade name + address, impostor's GSTIN, edited PDF
        company_name="Rajdhani Electricals", legal_name="Rajdhani Electricals Pvt Ltd",
        trade_name="Rajdhani Electricals", country="IN",
        pan="OSUCR0612K", gstin="36OSUCR0612K1ZO",
        bank_account="88746207284338", ifsc="BCBL0KXJ324",
        account_holder_name="Rajdhani Electricals Pvt Ltd",
        address="Shop 7, Lamington Road, Grant Road East, Mumbai, Maharashtra",
        pincode="400007",
        phone="+91 98200 61592", email="sales@rajdhanielectricals.example",
        signatory_name="Deepak Malhotra",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2020, 6, 18), layout=0,
                    edited_with="Adobe Photoshop 25.0", filename="GST_Certificate.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2020, 2, 27), layout=1, fmt="png",
                    filename="pan.png"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=2,
                    filename="Account_Statement.pdf"),
            DocSpec(doc_type=ADDR, issued_on=FRESH, layout=0, filename="light_bill.pdf"),
        ],
    ),
    # -- evaluation set ------------------------------------------------------------------
    "V07": VendorSpec(  # GSTIN cancelled in the registry
        company_name="Prakash Steel Fabricators", legal_name="Prakash Steel Fabricators Pvt Ltd",
        trade_name="Prakash Steel Fabricators", country="IN",
        pan="ESWCP4413S", gstin="33ESWCP4413S1ZH",
        bank_account="02881399320222", ifsc="DCOB0X289TU",
        account_holder_name="Prakash Steel Fabricators Pvt Ltd",
        address="No 23, SIDCO Industrial Estate, Ambattur, Chennai, Tamil Nadu",
        pincode="600098",
        phone="+91 94440 72519", email="accounts@prakashsteel.example",
        signatory_name="Senthil Murugan", registry_status="Cancelled",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2018, 5, 9), layout=2,
                    filename="GST_certificate_Prakash.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2015, 10, 1), layout=0, fmt="png",
                    filename="scan_0031.png"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=0, filename="cancelled_cheque.pdf"),
            DocSpec(doc_type=ADDR, issued_on=BUILD_DATE - timedelta(days=24), layout=0,
                    filename="EB_bill.pdf"),
        ],
    ),
    "V08": VendorSpec(  # GSTIN suspended in the registry
        company_name="Anand Auto Components", legal_name="Anand Auto Components Pvt Ltd",
        trade_name="Anand Auto Components", country="IN",
        pan="CRZCA1772K", gstin="29CRZCA1772K1ZU",
        bank_account="70646673841", ifsc="KMBL0SWKAJD",
        account_holder_name="Anand Auto Components Pvt Ltd",
        address="No 88, Bommasandra Industrial Area, Bengaluru, Karnataka", pincode="560099",
        phone="+91 98450 63271", email="finance@anandauto.example",
        signatory_name="Kiran Hegde", registry_status="Suspended",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2019, 2, 12), layout=1,
                    filename="GSTRegistration.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2018, 8, 30), layout=2, filename="PAN_card.pdf"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=1, filename="bank_letter.pdf"),
            DocSpec(doc_type=ADDR, issued_on=BUILD_DATE - timedelta(days=17), layout=2,
                    fmt="png", filename="IMG_4471.png"),
        ],
    ),
    "V09": VendorSpec(  # legal name is exactly a UN-listed entity (WATCHLIST_PICKS)
        company_name="Congomet Trading House", legal_name="CONGOMET TRADING HOUSE",
        trade_name="Congomet Trading House", country="IN",
        pan="YUMFC7070V", gstin="27YUMFC7070V1ZM",
        bank_account="89101776839", ifsc="SUBK0NPZX8T",
        account_holder_name="CONGOMET TRADING HOUSE",
        address="Office 12, Masjid Bunder Road, Mumbai, Maharashtra", pincode="400003",
        phone="+91 98670 24851", email="info@congomet.example",
        signatory_name="Rohan Kapoor",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2022, 3, 7), layout=0,
                    filename="GST_Certificate.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2021, 11, 19), layout=0, fmt="png",
                    filename="pan_scan.png"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=2, filename="statement.pdf"),
            DocSpec(doc_type=ADDR, issued_on=BUILD_DATE - timedelta(days=28), layout=1,
                    filename="leave_and_license.pdf"),
        ],
    ),
    "V10": VendorSpec(  # signatory near-matches an MHA UAPA individual (score 85-91)
        company_name="Chinar Handicrafts", legal_name="Chinar Handicrafts Pvt Ltd",
        trade_name="Chinar Handicrafts", country="IN",
        pan="ECDCC1012M", gstin="01ECDCC1012M1Z4",
        bank_account="647013384919", ifsc="BCBL08D514I",
        account_holder_name="Chinar Handicrafts Pvt Ltd",
        address="Lal Chowk, Residency Road, Srinagar, Jammu and Kashmir", pincode="190001",
        phone="+91 94190 52731", email="accounts@chinarhandicrafts.example",
        signatory_name="Firdous Ahmad Butt",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2020, 10, 14), layout=2,
                    filename="GST_REG-06.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2020, 9, 2), layout=1, filename="pan.pdf"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=0, fmt="png",
                    filename="cheque_scan.png"),
            DocSpec(doc_type=ADDR, issued_on=BUILD_DATE - timedelta(days=15), layout=0,
                    filename="electricity_bill.pdf"),
        ],
    ),
    "V11": VendorSpec(  # address proof 140 days old
        company_name="Nilgiri Tea Exports", legal_name="Nilgiri Tea Exports Pvt Ltd",
        trade_name="Nilgiri Tea Exports", country="IN",
        pan="FWZCN3092U", gstin="33FWZCN3092U1ZU",
        bank_account="93636962594", ifsc="KMBL0RPY6M4",
        account_holder_name="Nilgiri Tea Exports Pvt Ltd",
        address="No 7, Race Course Road, Coimbatore, Tamil Nadu", pincode="641018",
        phone="+91 94430 18275", email="nilgiriteaexports@yahoo.co.in",
        signatory_name="Arun Subramaniam",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2017, 9, 25), layout=1,
                    filename="GST_Certificate.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2016, 1, 18), layout=2, filename="PAN.pdf"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=1, filename="bank_letter.pdf"),
            DocSpec(doc_type=ADDR, issued_on=BUILD_DATE - timedelta(days=140), layout=2,
                    filename="broadband_bill_jul.pdf"),
        ],
    ),
    "V12": VendorSpec(  # form GSTIN has a typo in the check character; certificate is right
        company_name="Rathi Chemicals", legal_name="Rathi Chemicals Pvt Ltd",
        trade_name="Rathi Chemicals", country="IN",
        pan="DCPCR8396O", gstin="24DCPCR8396O1Z7",
        bank_account="90193681170604", ifsc="BCBL054LBQG",
        account_holder_name="Rathi Chemicals Pvt Ltd",
        address="Plot 221, Sachin GIDC, Surat, Gujarat", pincode="394230",
        phone="+91 98250 47163", email="purchase@rathichemicals.example",
        signatory_name="Nikhil Rathi",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2019, 7, 1), layout=0,
                    values={"gstin": "24DCPCR8396O1Z1"}, filename="GST_Certificate.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2019, 5, 6), layout=0, fmt="png",
                    filename="document(1).png"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=2, filename="bank_statement.pdf"),
            DocSpec(doc_type=ADDR, issued_on=BUILD_DATE - timedelta(days=22), layout=0,
                    filename="electricity_bill_oct.pdf"),
        ],
    ),
    "V13": VendorSpec(  # PAN entered (and uploaded) is the director's own, not the GSTIN's
        company_name="Ojas Lifesciences", legal_name="Ojas Lifesciences Pvt Ltd",
        trade_name="Ojas Lifesciences", country="IN",
        pan="JZDPR5134C", gstin="36SGKCO0147N1ZA",
        bank_account="542207649392", ifsc="DCOB0PI1KHU",
        account_holder_name="Ojas Lifesciences Pvt Ltd",
        address="Plot 45, IDA Jeedimetla, Hyderabad, Telangana", pincode="500055",
        phone="+91 99490 26583", email="accounts@ojaslifesciences.example",
        signatory_name="Srinivas Reddy",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2021, 1, 11), layout=1,
                    filename="GST_REG06.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2012, 4, 23), layout=1, fmt="png",
                    values={"name": "Srinivas Reddy"}, filename="pan_card_director.png"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=0, filename="cancelled_cheque.pdf"),
            DocSpec(doc_type=ADDR, issued_on=BUILD_DATE - timedelta(days=19), layout=1,
                    filename="rent_agreement.pdf"),
        ],
    ),
    "V14": VendorSpec(  # claims Germany but gives a French-format VAT number
        company_name="Brandt Logistik", legal_name="Brandt Logistik GmbH",
        trade_name="Brandt Logistik", country="DE",
        vat_number="FR15808465901", iban="DE05422480845438790788",
        account_holder_name="Brandt Logistik GmbH",
        address="Landsberger Strasse 302, 80687 München", pincode="80687",
        phone="+49 89 5123 4471", email="buchhaltung@brandt-logistik.example",
        signatory_name="Jonas Weber",
        docs=[
            DocSpec(doc_type=VAT, issued_on=date(2020, 3, 4), layout=0,
                    filename="USt-IdNr_Bestaetigung.pdf"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=1, filename="Bankbestaetigung.pdf"),
            DocSpec(doc_type=ADDR, issued_on=BUILD_DATE - timedelta(days=26), layout=0,
                    filename="Stromrechnung.pdf"),
        ],
    ),
    "V15": VendorSpec(  # clean German vendor
        company_name="Rheinwerk Feinmechanik", legal_name="Rheinwerk Feinmechanik GmbH",
        trade_name="Rheinwerk Feinmechanik", country="DE",
        vat_number="DE545119819", iban="DE98528695438888205213",
        account_holder_name="Rheinwerk Feinmechanik GmbH",
        address="Bonner Strasse 211, 50968 Köln", pincode="50968",
        phone="+49 221 3398 1270", email="finanzen@rheinwerk-feinmechanik.example",
        signatory_name="Sabine Hoffmann",
        docs=[
            DocSpec(doc_type=VAT, issued_on=date(2019, 6, 12), layout=1,
                    filename="VAT_certificate.pdf"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=0, filename="IBAN_Nachweis.pdf"),
            DocSpec(doc_type=ADDR, issued_on=BUILD_DATE - timedelta(days=21), layout=2,
                    fmt="png", filename="scan_20261106.png"),
        ],
    ),
    "V16": VendorSpec(  # Dutch vendor, IBAN check digits transposed (documents match the form)
        company_name="Van Dijk Tuinbouw", legal_name="Van Dijk Tuinbouw B.V.",
        trade_name="Van Dijk Tuinbouw", country="NL",
        vat_number="NL089069695B01", iban="NL57VMZB2896725815",
        account_holder_name="Van Dijk Tuinbouw B.V.",
        address="Westlandseweg 40, 2291 PG Wateringen", pincode="2291 PG",
        phone="+31 174 29 4410", email="administratie@vandijktuinbouw.example",
        signatory_name="Pieter de Vries",
        docs=[
            DocSpec(doc_type=VAT, issued_on=date(2018, 10, 8), layout=2,
                    filename="btw_bevestiging.pdf"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=2, filename="rekeningafschrift.pdf"),
            DocSpec(doc_type=ADDR, issued_on=BUILD_DATE - timedelta(days=14), layout=1,
                    filename="huurovereenkomst.pdf"),
        ],
    ),
    "V17": VendorSpec(  # phone number shared with APPROVED seed Lotus Office Supplies
        company_name="Indus Courier Services", legal_name="Indus Courier Services Pvt Ltd",
        trade_name="Indus Courier Services", country="IN",
        pan="LBFCI2282D", gstin="07LBFCI2282D1ZG",
        bank_account="13543795962", ifsc="SUBK0SUE2IG",
        account_holder_name="Indus Courier Services Pvt Ltd",
        address="C 21, Okhla Industrial Area Phase 1, New Delhi, Delhi", pincode="110020",
        phone=LOTUS_PHONE, email="billing@induscourier.example",
        signatory_name="Gaurav Bhatia",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2022, 7, 19), layout=2,
                    filename="GST_Certificate.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2022, 5, 30), layout=0, fmt="png",
                    filename="WhatsApp Image 2026-11-02 at 10.14.32.png"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=1, filename="bank_letter.pdf"),
            DocSpec(doc_type=ADDR, issued_on=BUILD_DATE - timedelta(days=12), layout=2,
                    filename="internet_bill.pdf"),
        ],
    ),
    "V18": VendorSpec(  # registered at a corporate-services office shared with three seeds
        company_name="Zenith Analytics", legal_name="Zenith Analytics Pvt Ltd",
        trade_name="Zenith Analytics", country="IN",
        pan="INPCZ8834A", gstin="27INPCZ8834A1ZX",
        bank_account="38456990957", ifsc="KMBL06VKNEP",
        account_holder_name="Zenith Analytics Pvt Ltd",
        address=REGISTERED_AGENT_ADDRESS[0], pincode=REGISTERED_AGENT_ADDRESS[1],
        phone="+91 98190 52364", email="hello@zenithanalytics.example",
        signatory_name="Priya Menon",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2023, 1, 9), layout=0,
                    filename="GST_Certificate.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2022, 12, 1), layout=2, filename="PAN.pdf"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=2, filename="statement_oct.pdf"),
            DocSpec(doc_type=ADDR, issued_on=BUILD_DATE - timedelta(days=25), layout=1,
                    filename="office_lease.pdf"),
        ],
    ),
    "V19": VendorSpec(  # uses a gmail.com address, like many other vendors
        company_name="Hooghly Jute Products", legal_name="Hooghly Jute Products Pvt Ltd",
        trade_name="Hooghly Jute Products", country="IN",
        pan="KYTCH1623V", gstin="19KYTCH1623V1ZW",
        bank_account="859811187926", ifsc="BCBL0O7A7JE",
        account_holder_name="Hooghly Jute Products Pvt Ltd",
        address="14, Strand Road, Kolkata, West Bengal", pincode="700001",
        phone="+91 98300 46219", email="hooghlyjute@gmail.com",
        signatory_name="Subhash Chatterjee",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2018, 2, 26), layout=1,
                    filename="gst.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2017, 11, 13), layout=0, fmt="png",
                    filename="IMG_20261029_093011.png"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=0, filename="cheque.pdf"),
            DocSpec(doc_type=ADDR, issued_on=BUILD_DATE - timedelta(days=30), layout=0,
                    filename="CESC_bill.pdf"),
        ],
    ),
    "V20": VendorSpec(  # every document a clean scan turned 90 degrees
        company_name="Konark Ceramics", legal_name="Konark Ceramics Pvt Ltd",
        trade_name="Konark Ceramics", country="IN",
        pan="ESTCK0342E", gstin="21ESTCK0342E1ZR",
        bank_account="53262767741068", ifsc="DCOB0GHX6YC",
        account_holder_name="Konark Ceramics Pvt Ltd",
        address="Plot 9, Mancheswar Industrial Estate, Bhubaneswar, Odisha", pincode="751010",
        phone="+91 94370 51238", email="accounts@konarkceramics.example",
        signatory_name="Bibhuti Mohanty",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2020, 4, 6), layout=0, fmt="png", rotate=90,
                    filename="scan_0001.png"),
            DocSpec(doc_type=PAN, issued_on=date(2019, 3, 8), layout=1, fmt="png", rotate=90,
                    filename="scan_0002.png"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=1, fmt="png", rotate=90,
                    filename="scan_0003.png"),
            DocSpec(doc_type=ADDR, issued_on=BUILD_DATE - timedelta(days=18), layout=0,
                    fmt="png", rotate=90, filename="scan_0004.png"),
        ],
    ),
    "V21": VendorSpec(  # PAN card photographed out of focus
        company_name="Mandovi Boatbuilders", legal_name="Mandovi Boatbuilders Pvt Ltd",
        trade_name="Mandovi Boatbuilders", country="IN",
        pan="DTBCM9220P", gstin="30DTBCM9220P1Z9",
        bank_account="33080152817052", ifsc="SUBK0GI5R3X",
        account_holder_name="Mandovi Boatbuilders Pvt Ltd",
        address="Survey 112, Verna Industrial Estate, Verna, Goa", pincode="403722",
        phone="+91 98221 63470", email="mandoviboats@gmail.com",
        signatory_name="Francis Fernandes",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2021, 5, 17), layout=2,
                    filename="GST_Certificate.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2021, 3, 29), layout=0, fmt="png", blur=8.0,
                    filename="IMG_8812.png"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=2, filename="statement.pdf"),
            DocSpec(doc_type=ADDR, issued_on=BUILD_DATE - timedelta(days=16), layout=0,
                    filename="electricity_bill.pdf"),
        ],
    ),
    "V22": VendorSpec(  # bank letter re-saved through an online PDF editor; all else clean
        company_name="Aravali Stone Crafts", legal_name="Aravali Stone Crafts Pvt Ltd",
        trade_name="Aravali Stone Crafts", country="IN",
        pan="BKECA1619O", gstin="08BKECA1619O1ZW",
        bank_account="72207509584116", ifsc="KMBL0KS3X2V",
        account_holder_name="Aravali Stone Crafts Pvt Ltd",
        address="G 112, RIICO Industrial Area, Sitapura, Jaipur, Rajasthan", pincode="302022",
        phone="+91 94140 37281", email="exports@aravalistone.example",
        signatory_name="Manish Agarwal",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2019, 12, 9), layout=1,
                    filename="GST_Certificate.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2019, 10, 15), layout=2, filename="PAN.pdf"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=1, edited_with="iLovePDF",
                    filename="bank_letter_signed.pdf"),
            DocSpec(doc_type=ADDR, issued_on=BUILD_DATE - timedelta(days=23), layout=2,
                    filename="broadband_bill.pdf"),
        ],
    ),
    "V23": VendorSpec(  # PAN card shows a different PAN from the one typed
        company_name="Tapti Cotton Ginning", legal_name="Tapti Cotton Ginning Pvt Ltd",
        trade_name="Tapti Cotton Ginning", country="IN",
        pan="SSQCT3323C", gstin="27SSQCT3323C1ZW",
        bank_account="93020406375763", ifsc="BCBL098RLA1",
        account_holder_name="Tapti Cotton Ginning Pvt Ltd",
        address="Plot 31, MIDC Area, Jalgaon, Maharashtra", pincode="425003",
        phone="+91 94220 18376", email="office@tapticotton.example",
        signatory_name="Sunil Patil",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2018, 8, 20), layout=2,
                    filename="GST_Certificate.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2018, 6, 4), layout=0, fmt="png",
                    values={"pan": "XUWCT9432D"}, filename="scan_0047.png"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=0, filename="cancelled_cheque.pdf"),
            DocSpec(doc_type=ADDR, issued_on=BUILD_DATE - timedelta(days=20), layout=1,
                    filename="rent_agreement.pdf"),
        ],
    ),
    "V24": VendorSpec(  # PAN card never uploaded
        company_name="Gwalior Agri Inputs", legal_name="Gwalior Agri Inputs Pvt Ltd",
        trade_name="Gwalior Agri Inputs", country="IN",
        pan="TQNCG2314Q", gstin="23TQNCG2314Q1ZX",
        bank_account="914939029339", ifsc="DCOB084M2SF",
        account_holder_name="Gwalior Agri Inputs Pvt Ltd",
        address="Plot 6, Industrial Area, Gwalior, Madhya Pradesh", pincode="474002",
        phone="+91 94250 63817", email="accounts@gwalioragri.example",
        signatory_name="Rakesh Tomar",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2020, 8, 24), layout=0,
                    filename="GST_Certificate.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2020, 6, 10), omit=True),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=2, filename="bank_statement.pdf"),
            DocSpec(doc_type=ADDR, issued_on=BUILD_DATE - timedelta(days=27), layout=0,
                    fmt="png", filename="doc_scan_3.png"),
        ],
    ),
    "V25": VendorSpec(  # registry spells the legal name differently (REGISTRY_OVERRIDES)
        company_name="Saraswati Educational Publishers",
        legal_name="Saraswati Educational Publishers Pvt Ltd",
        trade_name="Saraswati Educational Publishers", country="IN",
        pan="YWKCS0950P", gstin="09YWKCS0950P1ZT",
        bank_account="844563804807", ifsc="SUBK0AQCG2L",
        account_holder_name="Saraswati Educational Publishers Pvt Ltd",
        address="45, Hazratganj, Lucknow, Uttar Pradesh", pincode="226001",
        phone="+91 94150 27164", email="accounts@saraswatipublishers.example",
        signatory_name="Alok Srivastava",
        docs=[
            DocSpec(doc_type=GST, issued_on=date(2017, 12, 4), layout=1,
                    filename="GST_Certificate.pdf"),
            DocSpec(doc_type=PAN, issued_on=date(2016, 9, 26), layout=1, filename="PAN.pdf"),
            DocSpec(doc_type=BANK, issued_on=RECENT, layout=1, filename="bank_letter.pdf"),
            DocSpec(doc_type=ADDR, issued_on=BUILD_DATE - timedelta(days=13), layout=2,
                    filename="broadband_bill.pdf"),
        ],
    ),
}

# The address proof E3 uploads through the vendor portal (written to scenarios/E3/reply/).
E3_REPLY = DocSpec(doc_type=ADDR, issued_on=BUILD_DATE - timedelta(days=9), layout=0,
                   filename="address_proof_electricity.pdf")

# Registry row tweaks per scenario (fields of RegistryRow; applied on top of the form).
REGISTRY_OVERRIDES: dict[str, dict[str, str]] = {
    "E2A": {"legal_name": "SHARMA TRADERS PRIVATE LIMITED"},
    # E4: the registry row at this trade name + pincode carries the real business's GSTIN.
    "E4": {"gstin": "27OCCCR2817Z1ZX"},
    # V12: the registry knows the correct GSTIN (the one on the certificate), not the typo.
    "V12": {"gstin": "24DCPCR8396O1Z1"},
    "V25": {"legal_name": "Saraswati Educational Publications Pvt Ltd"},
}

# Extra registry rows not tied to a form. E4's GSTIN is registered - to a same-named entity
# in another state - so the registry status/name checks pass and only the trade-name +
# pincode lookup exposes the swap.
REGISTRY_EXTRA: list[dict[str, str]] = [
    {"gstin": "36OSUCR0612K1ZO", "legal_name": "Rajdhani Electricals Pvt Ltd",
     "trade_name": "Rajdhani Electricals",
     "address": "Flat 3B, Kukatpally Housing Board Colony, Hyderabad, Telangana",
     "pincode": "500072", "registry_status": "Active"},
]

_AGENT_ADDR, _AGENT_PIN = REGISTERED_AGENT_ADDRESS

SEED_VENDORS: list[SeedVendor] = [
    SeedVendor(name="Apex Global Traders", status="REJECTED", identifiers=SeedIdentifiers(
        gstin="27NFJFA5143N1ZJ", pan="NFJFA5143N", bank_account=APEX_ACCOUNT, ifsc=APEX_IFSC,
        phone="+91 98201 77345", email="apexglobal.traders@gmail.com",
        address="Unit 5, Dana Bunder, Masjid Bunder, Mumbai, Maharashtra", pincode="400009",
        signatory_name="Sameer Khanna")),
    SeedVendor(name="Lotus Office Supplies Pvt Ltd", status="APPROVED",
               identifiers=SeedIdentifiers(
        gstin="07XEICL2006T1Z9", pan="XEICL2006T", bank_account="5596093513787",
        ifsc="DCOB07N0NMW", phone=LOTUS_PHONE, email="orders@lotusoffice.example",
        address="F 34, Lajpat Nagar 2, New Delhi, Delhi", pincode="110024",
        signatory_name="Neha Arora")),
    SeedVendor(name="Bluewave Exports Pvt Ltd", status="APPROVED", identifiers=SeedIdentifiers(
        gstin="27VSHCB1001E1ZT", pan="VSHCB1001E", bank_account="1983806874404",
        ifsc="KMBL05VU4FU", phone="+91 98201 33908", email="contact@bluewaveexports.example",
        address=_AGENT_ADDR, pincode=_AGENT_PIN, signatory_name="Karan Mehra")),
    SeedVendor(name="Orbit Consulting LLP", status="APPROVED", identifiers=SeedIdentifiers(
        gstin="27MOKFO1301T1ZQ", pan="MOKFO1301T", bank_account="89693329085",
        ifsc="SUBK0VKWG6E", phone="+91 98673 21480", email="partners@orbitconsulting.example",
        address=_AGENT_ADDR, pincode=_AGENT_PIN, signatory_name="Ritu Bansal")),
    SeedVendor(name="Tarang Media Pvt Ltd", status="UNDER_REVIEW", identifiers=SeedIdentifiers(
        gstin="27BVLCT4124X1Z4", pan="BVLCT4124X", bank_account="788132500956",
        ifsc="BCBL01SR4A0", phone="+91 99300 58127", email="studio@tarangmedia.example",
        address=_AGENT_ADDR, pincode=_AGENT_PIN, signatory_name="Aditya Rao")),
    SeedVendor(name="Nimbus Hardware Pvt Ltd", status="APPROVED", identifiers=SeedIdentifiers(
        gstin="29UYQCN8944J1ZK", pan="UYQCN8944J", bank_account="431671754557",
        ifsc="DCOB0TRVTP6", phone="+91 99001 72436", email="nimbushardware@gmail.com",
        address="No 19, SP Road, Bengaluru, Karnataka", pincode="560002",
        signatory_name="Prakash Gowda")),
    SeedVendor(name="Crescent Fabrics Pvt Ltd", status="REJECTED", identifiers=SeedIdentifiers(
        gstin="24XNWCC3884Y1ZR", pan="XNWCC3884Y", bank_account="92021031437",
        ifsc="KMBL0JBHTJ7", phone="+91 98987 40312", email="crescentfabrics@yahoo.co.in",
        address="Shop 210, Ring Road Textile Market, Surat, Gujarat", pincode="395002",
        signatory_name="Jignesh Shah")),
    SeedVendor(name="Pinnacle Steel Traders", status="UNDER_REVIEW",
               identifiers=SeedIdentifiers(
        gstin="27NUNFP4807N1Z4", pan="NUNFP4807N", bank_account="923117122343",
        ifsc="SUBK0FD0YG5", phone="+91 97660 28415", email="pinnaclesteel.pune@gmail.com",
        address="Survey 54, Bhosari MIDC, Pune, Maharashtra", pincode="411026",
        signatory_name="Sachin Jadhav")),
    SeedVendor(name="Hafen Logistik GmbH", status="APPROVED", identifiers=SeedIdentifiers(
        country="DE", vat_number="DE250524441", iban="DE08701391089244231862",
        phone="+49 40 3087 5512", email="konto@hafen-logistik.example",
        address="Hafenstrasse 17, 20457 Hamburg", pincode="20457",
        signatory_name="Katrin Vogel")),
]

GROUND_TRUTH: dict[str, dict] = {
    "HP": {"expected": "APPROVED", "codes": []},
    "E1": {"expected": "REJECTED", "codes": ["SHARED_BANK_WITH_REJECTED"]},
    "E2A": {"expected": "APPROVED", "codes": []},
    "E2B": {"expected": "PENDING_VENDOR", "codes": ["BANK_ACCOUNT_NOT_IN_COMPANY_NAME"]},
    "E3": {"expected": "PENDING_VENDOR", "codes": ["DOC_MISSING"]},
    "E4": {"expected": "REJECTED", "codes": ["REGISTRY_GSTIN_MISMATCH", "EDIT_METADATA"]},
    "V07": {"expected": "REJECTED", "codes": ["GSTIN_CANCELLED"]},
    "V08": {"expected": "REJECTED", "codes": ["GSTIN_SUSPENDED"]},
    "V09": {"expected": "REJECTED", "codes": ["SANCTIONS_HIT"]},
    "V10": {"expected": "PENDING_STAFF", "codes": ["SANCTIONS_POSSIBLE"]},
    "V11": {"expected": "PENDING_VENDOR", "codes": ["DOC_STALE"]},
    "V12": {"expected": "PENDING_VENDOR", "codes": ["FIELD_INVALID", "FIELD_MISMATCH"]},
    "V13": {"expected": "PENDING_VENDOR", "codes": ["FIELD_INVALID"]},
    "V14": {"expected": "PENDING_VENDOR", "codes": ["FIELD_INVALID"]},
    "V15": {"expected": "APPROVED", "codes": []},
    "V16": {"expected": "PENDING_VENDOR", "codes": ["FIELD_INVALID"]},
    "V17": {"expected": "PENDING_STAFF", "codes": ["GRAPH_LINK_REVIEW"]},
    "V18": {"expected": "APPROVED", "codes": []},
    "V19": {"expected": "APPROVED", "codes": []},
    "V20": {"expected": "APPROVED", "codes": []},
    "V21": {"expected": "PENDING_STAFF", "codes": ["LOW_CONFIDENCE"]},
    "V22": {"expected": "PENDING_STAFF", "codes": ["EDIT_METADATA"]},
    "V23": {"expected": "PENDING_VENDOR", "codes": ["FIELD_MISMATCH"]},
    "V24": {"expected": "PENDING_VENDOR", "codes": ["DOC_MISSING"]},
    "V25": {"expected": "PENDING_STAFF", "codes": ["REGISTRY_NAME_PARTIAL"]},
}
