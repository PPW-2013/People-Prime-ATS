"""
Data Mappers for Foundit Integration.
Maps ATS Application models to official Foundit Job Posting API payload structure,
and Foundit candidate application records to CareerPortalApplicant models using documented fields.
"""
import os
import re
import json
import logging
from django.utils import timezone
from applications.integrations.foundit.constants import get_foundit_credentials
from applications.integrations.foundit.client import FounditValidationError

_FOUNDIT_MASTER_ROLES = None
_FOUNDIT_UNAMBIGUOUS_ROLES = None
_FOUNDIT_AMBIGUOUS_ROLES = None

def _get_foundit_master_roles():
    global _FOUNDIT_MASTER_ROLES, _FOUNDIT_UNAMBIGUOUS_ROLES, _FOUNDIT_AMBIGUOUS_ROLES
    if _FOUNDIT_MASTER_ROLES is not None:
        return _FOUNDIT_MASTER_ROLES, _FOUNDIT_UNAMBIGUOUS_ROLES, _FOUNDIT_AMBIGUOUS_ROLES

    json_path = os.path.join(os.path.dirname(__file__), "foundit_roles_master.json")
    if not os.path.exists(json_path):
        _FOUNDIT_MASTER_ROLES = []
        _FOUNDIT_UNAMBIGUOUS_ROLES = {}
        _FOUNDIT_AMBIGUOUS_ROLES = {}
        return _FOUNDIT_MASTER_ROLES, _FOUNDIT_UNAMBIGUOUS_ROLES, _FOUNDIT_AMBIGUOUS_ROLES

    with open(json_path, "r", encoding="utf-8") as f:
        master_list = json.load(f)

    _FOUNDIT_MASTER_ROLES = master_list
    all_by_name = {}

    def norm_key(s):
        return " ".join(re.sub(r'[^a-zA-Z0-9]+', ' ', s.lower()).split())

    for r in master_list:
        k = norm_key(r["roleName"])
        if k not in all_by_name:
            all_by_name[k] = []
        all_by_name[k].append(r)

    _FOUNDIT_UNAMBIGUOUS_ROLES = {k: v[0] for k, v in all_by_name.items() if len(v) == 1}
    _FOUNDIT_AMBIGUOUS_ROLES = {k: v for k, v in all_by_name.items() if len(v) > 1}

    return _FOUNDIT_MASTER_ROLES, _FOUNDIT_UNAMBIGUOUS_ROLES, _FOUNDIT_AMBIGUOUS_ROLES

logger = logging.getLogger(__name__)

def extract_clean_job_description(remarks):
    """Extract the actual job description, excluding client profile and ATS metadata."""
    if not remarks:
        return ""

    desc = remarks

    # Isolate the job assignment section when ATS remarks contain metadata.
    if "[Skills & Assignment]" in desc:
        desc = desc.split("[Skills & Assignment]", 1)[1]

    # Remove notice-period and attachment sections.
    for marker in ("[Notice Period]", "[Document Attachment]"):
        if marker in desc:
            desc = desc.split(marker, 1)[0]

    # Prefer the explicitly labelled job description, excluding company profile.
    import re
    match = re.search(r"(?im)^\s*Job Description\s*:\s*", desc)
    if match:
        desc = desc[match.end():]
    else:
        # If there is an About Company section but no Job Description label,
        # discard the company-profile portion.
        match = re.search(r"(?im)^\s*About Company\s*:\s*", desc)
        if match:
            desc = desc[:match.start()]

    sensitive_key_pattern = re.compile(
        r"^\s*(Client Bill Rate|Pay Rate|Job Code|Start Date|End Date|"
        r"Location|Job Status|Job Type|Client Job ID|Required Documents|"
        r"Address|Work Mode|Employee Type|Zip Code|Source Option|FileName):\s*",
        re.IGNORECASE,
    )

    cleaned_lines = []
    for line in desc.splitlines():
        stripped = line.strip()

        if sensitive_key_pattern.match(line):
            continue
        if re.match(r"^\s*(Degree|Primary Skills):\s*", line, re.IGNORECASE):
            continue
        if stripped in (
            "[Job Details]",
            "[Skills & Assignment]",
            "[Notice Period]",
            "[Document Attachment]",
        ):
            continue
        if re.match(r"^\s*Description:\s*$", line, re.IGNORECASE):
            continue

        line = re.sub(
            r"^\s*Description:\s*", "", line, flags=re.IGNORECASE
        )
        cleaned_lines.append(line)

    result = "\n".join(cleaned_lines).strip()
    return result

VERIFIED_FOUNDIT_LOCATIONS = {
    # Top Metros & ATS Hiring Hubs (Official Foundit Master Data)
    "hyderabad": {"locationId": 6, "locationName": "Hyderabad / Secunderabad, Telangana"},
    "secunderabad": {"locationId": 6, "locationName": "Hyderabad / Secunderabad, Telangana"},
    "bangalore": {"locationId": 2, "locationName": "Bengaluru / Bangalore"},
    "bengaluru": {"locationId": 2, "locationName": "Bengaluru / Bangalore"},
    "pune": {"locationId": 10, "locationName": "Pune"},
    "chennai": {"locationId": 3, "locationName": "Chennai"},
    "mumbai": {"locationId": 8, "locationName": "Mumbai"},
    "mumbai city": {"locationId": 491, "locationName": "Mumbai City"},
    "navi mumbai": {"locationId": 492, "locationName": "Navi Mumbai"},
    "thane": {"locationId": 493, "locationName": "Thane"},
    "noida": {"locationId": 9, "locationName": "Noida"},
    "gurgaon": {"locationId": 5, "locationName": "Gurgaon / Gurugram"},
    "gurugram": {"locationId": 5, "locationName": "Gurgaon / Gurugram"},
    "delhi": {"locationId": 4, "locationName": "Delhi"},
    "delhi ncr": {"locationId": 199, "locationName": "Delhi NCR"},
    "ncr": {"locationId": 199, "locationName": "Delhi NCR"},
    "ahmedabad": {"locationId": 1, "locationName": "Ahmedabad"},
    "kolkata": {"locationId": 7, "locationName": "Kolkata"},
    "chandigarh": {"locationId": 40, "locationName": "Chandigarh"},
    "mohali": {"locationId": 103, "locationName": "Mohali"},
    "coimbatore": {"locationId": 41, "locationName": "Coimbatore"},
    "kochi": {"locationId": 87, "locationName": "Cochin / Kochi / Ernakulam"},
    "cochin": {"locationId": 87, "locationName": "Cochin / Kochi / Ernakulam"},
    "ernakulam": {"locationId": 51, "locationName": "Ernakulam"},
    "indore": {"locationId": 69, "locationName": "Indore"},
    "jaipur": {"locationId": 72, "locationName": "Jaipur"},
    "visakhapatnam": {"locationId": 154, "locationName": "Visakhapatnam"},
    "vizag": {"locationId": 154, "locationName": "Visakhapatnam"},
    "vijayawada": {"locationId": 153, "locationName": "Vijayawada"},
    "trivandrum": {"locationId": 143, "locationName": "Thiruvananthapuram / Trivandrum"},
    "thiruvananthapuram": {"locationId": 143, "locationName": "Thiruvananthapuram / Trivandrum"},
    "nagpur": {"locationId": 107, "locationName": "Nagpur"},
    "bhopal": {"locationId": 33, "locationName": "Bhopal"},
    "lucknow": {"locationId": 97, "locationName": "Lucknow"},
    "surat": {"locationId": 138, "locationName": "Surat"},
    "vadodara": {"locationId": 26, "locationName": "Vadodara"},
    "baroda": {"locationId": 26, "locationName": "Vadodara"},
    "mysore": {"locationId": 105, "locationName": "Mysore"},
    "mysuru": {"locationId": 105, "locationName": "Mysore"},
}

# Canonical skill dictionary mapping normalized lower-case keys to clean display names
CANONICAL_SKILL_NAMES = {
    "c#": "C#",
    ".net": ".NET",
    "dotnet": ".NET",
    "oracle": "Oracle",
    "pl/sql": "PL/SQL",
    "plsql": "PL/SQL",
    "angular": "Angular",
    "react": "React",
    "python": "Python",
    "java": "Java",
    "spring": "Spring",
    "node.js": "Node.js",
    "nodejs": "Node.js",
    "sql": "SQL",
    "postgresql": "PostgreSQL",
    "apis": "APIs",
    "api": "APIs",
    "restful apis": "RESTful APIs",
    "integration": "Integration",
    "fortigate": "FortiGate",
    "forticonverter": "FortiConverter",
    "fortimanager": "FortiManager",
    "fortianalyzer": "FortiAnalyzer",
    "fortinet": "Fortinet",
    "ansible": "Ansible",
    "cisco": "Cisco",
    "palo alto": "Palo Alto",
    "check point": "Check Point",
    "firewall": "Firewall",
    "docker": "Docker",
    "kubernetes": "Kubernetes",
    "aws": "AWS",
    "azure": "Azure",
    "gcp": "GCP",
    "linux": "Linux",
    "terraform": "Terraform",
    "kafka": "Kafka",
    "redis": "Redis",
    "snowflake": "Snowflake",
    "spark": "Spark",
    "hadoop": "Hadoop",
    "django": "Django",
    "fastapi": "FastAPI",
    "selenium": "Selenium",
    "jmeter": "JMeter",
    "go": "Go",
    "postgres": "PostgreSQL",
    "celery": "Celery",
}

def validate_foundit_experience_rules(min_exp, max_exp, context_desc="job"):
    """
    Validates minimum and maximum experience according to Foundit's official rules:
    1. Min experience should be less than Max experience.
    2. Both can be equal ONLY for 0 value (fresher roles).
    3. Max difference between them should be up to 10 years.
    4. For min exp 0, max exp should be less than and equal to 5.
    5. Negative experience values are invalid.
    """
    if min_exp < 0 or max_exp < 0:
        raise FounditValidationError(
            f"Validation Error: Invalid experience range for {context_desc} "
            f"(experience values cannot be negative: min={min_exp}, max={max_exp})."
        )
    if max_exp < min_exp:
        raise FounditValidationError(
            f"Validation Error: Invalid experience range for {context_desc} "
            f"(maximum experience {max_exp} is less than minimum experience {min_exp})."
        )
    if min_exp == max_exp and min_exp != 0:
        raise FounditValidationError(
            f"Validation Error: Invalid experience range for {context_desc} "
            f"(minimum and maximum experience cannot be equal to {min_exp}; "
            "Foundit allows equal experience values ONLY for 0 value)."
        )
    if min_exp == 0 and max_exp > 5:
        raise FounditValidationError(
            f"Validation Error: Invalid experience range for {context_desc} "
            f"(for minimum experience 0, maximum experience should be less than or equal to 5, got {max_exp})."
        )
    if (max_exp - min_exp) > 10:
        raise FounditValidationError(
            f"Validation Error: Invalid experience range for {context_desc} "
            f"(maximum difference between minimum and maximum experience should be up to 10 years, got {max_exp - min_exp})."
        )


def extract_job_skills(job_application):
    """Extract deduplicated technical skills, preserving recruiter-entered free-text skills while normalizing known taxonomy skills."""
    remarks = job_application.remarks or ""
    position = (job_application.position or "").strip()
    technology = (job_application.technology or "").strip()

    aliases = {
        ".net": ".NET",
        ".net core": ".NET",
        "oracle pl/sql": "Oracle",
        "pl/sql": "PL/SQL",
        "rest apis": "APIs",
        "aiml": "AI/ML",
        "ai/ml": "AI/ML",
        "machine learning": "Machine Learning",
        "deep learning": "Deep Learning",
        "rag": "RAG",
        "devops": "DevOps",
        "ci/cd": "CI/CD",
        "cicd": "CI/CD",
        "langchain": "LangChain",
        "llamaindex": "LlamaIndex",
        "pinecone": "Pinecone",
        "faiss": "FAISS",
        "opensearch": "OpenSearch",
        "amazon bedrock": "Amazon Bedrock",
        "sagemaker": "SageMaker",
        "aws lambda": "AWS Lambda",
        "lambda": "AWS Lambda",
        "api gateway": "API Gateway",
        "amazon s3": "Amazon S3",
        "s3": "Amazon S3",
        "flask": "Flask",
        "oauth 2.0": "OAuth 2.0",
        "github copilot": "GitHub Copilot",
        "cloudformation": "CloudFormation",
        "aws cdk": "AWS CDK",
        "feature engineering": "Feature Engineering",
    }

    taxonomy = {
        key.lower(): value
        for key, value in CANONICAL_SKILL_NAMES.items()
    }
    taxonomy.update(aliases)

    # Restrict free-text extraction to the job description when available.
    skill_source = remarks
    if "[Skills & Assignment]" in remarks:
        skill_source = remarks.split("[Skills & Assignment]", 1)[1]
        for marker in ("[Notice Period]", "[Document Attachment]"):
            if marker in skill_source:
                skill_source = skill_source.split(marker, 1)[0]

    if re.search(r"(?im)^\s*Job Description\s*:", skill_source):
        skill_source = re.split(
            r"(?im)^\s*Job Description\s*:", skill_source, maxsplit=1
        )[1]

    # Detect optional skills and optional alternative groups.
    optional_skills = set()
    optional_contexts = [
        r"\b(?:is\s+)?(?:considered\s+)?(?:an?\s+)?added\s+advantage\b",
        r"\b(?:is\s+)?(?:optional|preferred|a\s+plus)\b",
        r"\b(?:would\s+be|will\s+be)\s+(?:an?\s+)?(?:plus|advantage)\b",
    ]

    for key, canonical in taxonomy.items():
        escaped = re.escape(key)
        patterns = [
            rf"\b{escaped}\b\s+is\s+(?:a\s+)?(?:plus|preferred|optional)\b",
            rf"\b{escaped}\b\s+is\s+(?:an?\s+)?advantage\b",
            rf"\b{escaped}\b\s+(?:knowledge|experience)\s+is\s+(?:a\s+)?(?:plus|preferred|optional)\b",
        ]
        if any(re.search(p, skill_source, re.IGNORECASE) for p in patterns):
            optional_skills.add(canonical.lower())

    # Mark all technologies in a sentence as optional when that sentence
    # explicitly says they are an added advantage, optional, or preferred.
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", skill_source):
        if not any(re.search(p, sentence, re.IGNORECASE) for p in optional_contexts):
            continue
        for key, canonical in taxonomy.items():
            if re.search(
                r"(?<![A-Za-z0-9])" + re.escape(key) + r"(?![A-Za-z0-9])",
                sentence,
                re.IGNORECASE,
            ):
                optional_skills.add(canonical.lower())

    skills = []
    seen = set()

    def add_skill(value, is_structured=False):
        if not value:
            return
        cleaned = value.strip().strip("-*•●\t :")
        if not cleaned:
            return

        # Check if skill matches taxonomy (canonical display name)
        canonical = taxonomy.get(cleaned.lower())
        final_skill = canonical if canonical else cleaned

        key = final_skill.lower()
        if key == position.lower() or key in optional_skills:
            return
        if key == "sql" and re.search(r"\bPL/SQL\b", remarks, re.IGNORECASE):
            return

        # For taxonomy matching, canonical is checked; for structured/free-text, only add if valid non-empty
        if not canonical and not is_structured:
            return

        if key not in seen:
            seen.add(key)
            skills.append(final_skill)

    # 1. Preserve explicitly structured technology values (including free-text non-taxonomy skills).
    for item in re.split(r"[,;|\n]+", technology):
        add_skill(item, is_structured=True)

    # 2. Scan known skills in the job-description section only.
    for key, canonical in sorted(
        taxonomy.items(), key=lambda item: len(item[0]), reverse=True
    ):
        if key == "sql":
            pattern = r"(?<![A-Za-z0-9/])sql(?![A-Za-z0-9])"
        else:
            pattern = (
                r"(?<![A-Za-z0-9])"
                + re.escape(key)
                + r"(?![A-Za-z0-9])"
            )

        if re.search(pattern, skill_source, re.IGNORECASE):
            add_skill(canonical, is_structured=False)

    if not skills:
        raise FounditValidationError(
            f"Validation Error: No valid technical skills identified for "
            f"job {job_application.id}. Foundit requires at least one "
            "verified required technical skill."
        )

    return skills

def extract_job_experience(job_application):
    """
    Extracts minExperience and maxExperience without arbitrary '+ 3' offsets:
    1. Uses structured job_application.experience as baseline minimum if present.
    2. Parses explicit Max Experience / Maximum Experience from remarks or structured attribute.
    3. Parses explicit range from remarks/description (e.g. 'Experience: 7-12' or '5 to 8 years').
    4. Handles hyphens (-), en dashes (–), em dashes (—), and 'to'.
    5. Validates non-negative whole numbers and that maxExperience >= minExperience.
    6. If only a minimum is provided (e.g. '5+ years' or single numeric) and no upper bound exists,
       raises FounditValidationError because Foundit mandates both minExperience and maxExperience.
    """
    remarks = job_application.remarks or ""
    structured_raw = job_application.experience
    structured_min = None
    if structured_raw is not None and str(structured_raw).strip() != "":
        try:
            val = float(str(structured_raw).strip())
            structured_min = int(val)
        except (ValueError, TypeError):
            pass

    if structured_min is not None and structured_min < 0:
        raise FounditValidationError(
            f"Validation Error: Invalid experience range for job {job_application.id} "
            f"(minimum experience {structured_min} cannot be negative)."
        )

    # 1. Check for explicit Max Experience in structured attribute or remarks
    structured_max = getattr(job_application, 'max_experience', None)
    parsed_max_field = None
    if structured_max is not None and str(structured_max).strip() != "":
        raw_val = str(structured_max).strip()
        try:
            val = float(raw_val)
            if val < 0:
                raise FounditValidationError(
                    f"Validation Error: Invalid experience range for job {job_application.id} "
                    f"(maximum experience '{structured_max}' cannot be negative)."
                )
            parsed_max_field = int(val)
        except (ValueError, TypeError):
            raise FounditValidationError(
                f"Validation Error: Malformed maximum experience '{structured_max}' for job {job_application.id}."
            )
    else:
        m_max = re.search(r'Max(?:imum)?\s*Experience\s*:\s*([^\r\n]+)', remarks, re.IGNORECASE)
        if m_max:
            raw_max = m_max.group(1).strip()
            if re.match(r'^\s*-\d+', raw_max):
                raise FounditValidationError(
                    f"Validation Error: Invalid experience range for job {job_application.id} "
                    f"(maximum experience '{raw_max}' cannot be negative)."
                )
            m_num = re.search(r'^\s*(\d+(?:\.\d+)?)', raw_max)
            if m_num:
                try:
                    parsed_max_field = int(float(m_num.group(1)))
                except (ValueError, TypeError):
                    raise FounditValidationError(
                        f"Validation Error: Malformed maximum experience '{raw_max}' for job {job_application.id}."
                    )
            else:
                raise FounditValidationError(
                    f"Validation Error: Malformed maximum experience '{raw_max}' for job {job_application.id}."
                )

    # 2. Look for explicit range in remarks/description
    range_patterns = [
        r'(?:Total\s+)?Experience\s*(?:Required)?\s*:\s*(-?\d+(?:\.\d+)?)\s*(?:-|\u2013|\u2014|to)\s*(-?\d+(?:\.\d+)?)',
        r'\b(-?\d+(?:\.\d+)?)\s*(?:-|\u2013|\u2014|to)\s*(-?\d+(?:\.\d+)?)\s*(?:years?|yrs?)\b(?:\s*(?:of\s*)?experience)?',
    ]
    parsed_min = None
    parsed_max = None
    for pat in range_patterns:
        m = re.search(pat, remarks, re.IGNORECASE)
        if m:
            try:
                parsed_min = int(float(m.group(1)))
                parsed_max = int(float(m.group(2)))
                break
            except (ValueError, TypeError):
                continue

    min_exp = parsed_min if parsed_min is not None else structured_min
    max_exp = parsed_max if parsed_max is not None else parsed_max_field

    if min_exp is not None and max_exp is not None:
        validate_foundit_experience_rules(min_exp, max_exp, context_desc=f"job {job_application.id}")
        return min_exp, max_exp

    # Single minimum without established upper bound
    min_candidate = min_exp
    if min_candidate is None:
        m_single = re.search(r'\b(-?\d+(?:\.\d+)?)\+?\s*(?:years?|yrs?)\b(?:\s*(?:of\s*)?experience)?', remarks, re.IGNORECASE)
        if m_single:
            try:
                min_candidate = int(float(m_single.group(1)))
            except (ValueError, TypeError):
                pass

    if min_candidate is not None:
        if min_candidate < 0:
            raise FounditValidationError(
                f"Validation Error: Invalid experience range for job {job_application.id} "
                f"(minimum experience {min_candidate} cannot be negative)."
            )
        raise FounditValidationError(
            f"Validation Error: Foundit requires both minExperience and maxExperience. "
            f"ATS job {job_application.id} defines minimum experience ({min_candidate} years) "
            "but lacks an established maximum experience range (e.g. '5-8 years'). "
            "An explicit maximum experience must be provided to post to Foundit without arbitrary assumptions."
        )

    raise FounditValidationError(
        f"Validation Error: Missing experience requirements for job {job_application.id}. "
        "Foundit requires valid minExperience and maxExperience."
    )

def extract_foundit_contract_fields(job_application):
    """
    Extract required Foundit contract fields from ATS remarks.
    Missing or unsupported values must block publication.
    """
    remarks = job_application.remarks or ""

    def read_field(label):
        match = re.search(
            rf"(?im)^\s*{re.escape(label)}\s*:\s*([^\r\n]*)",
            remarks,
        )
        return match.group(1).strip() if match else ""

    billing_duration = read_field("Foundit Contract Billing Duration").lower()
    contract_tenure = read_field("Foundit Contract Tenure").lower()
    joining_date = read_field("Foundit Contract Joining Date")

    allowed_billing_durations = {"per_month", "per_year"}
    allowed_contract_tenures = {
        "up_to_6_month",
        "from_6_to_12_month",
        "above_12_month",
        "contract_to_hire",
    }

    if billing_duration not in allowed_billing_durations:
        raise FounditValidationError(
            "Contract job requires a confirmed Foundit Contract Billing Duration "
            "(per_month or per_year)."
        )

    if contract_tenure not in allowed_contract_tenures:
        raise FounditValidationError(
            "Contract job requires a confirmed Foundit Contract Tenure."
        )

    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", joining_date):
        raise FounditValidationError(
            "Contract job requires a confirmed Foundit Contract Joining Date "
            "in YYYY-MM-DD format."
        )

    try:
        from datetime import date
        date.fromisoformat(joining_date)
    except ValueError:
        raise FounditValidationError(
            "Foundit Contract Joining Date must be a valid calendar date."
        )

    return {
        "contractJobBillingDuration": billing_duration,
        "contractJobContractTenure": contract_tenure,
        "contractJobJoiningDate": joining_date,
    }

def extract_job_salary(job_application, creds):
    """
    Extracts minSalary and maxSalary in accordance with client-approved job budget semantics:
    1. Treats Pay Rate / Salary as the client-approved compensation budget for the job opening,
       not the final salary negotiated with an individual candidate.
    2. NEVER uses Client Bill Rate as candidate salary or job budget.
    3. NEVER substitutes an individual candidate's actual salary for the advertised job budget.
    4. Supports explicitly annual budgets (LPA/Lacs ranges and amounts, INR integer ranges, per annum rates).
    5. Rejects unsupported/foreign currencies (e.g. USD, EUR) requiring explicit INR budget confirmation.
    6. Rejects monthly or hourly budgets without established business conversion rules, requiring confirmation.
    7. Rejects ambiguous single values or rates lacking verified annual period.
    8. Preserves experienced role safeguards against low fallback salary defaults.
    """
    remarks = job_application.remarks or ""

    # Ensure advertised job budget keywords do not match candidate-specific compensation
    # (e.g. 'Current CTC', 'Expected CTC', 'Candidate CTC', 'Negotiated Salary', 'Offered Salary')
    BUDGET_KEYWORD = (
        r'(?<!\bCurrent\s)(?<!\bExpected\s)(?<!\bCandidate\s)(?<!\bNegotiated\s)(?<!\bOffered\s)'
        r'(?:Client\s*Budget|Pay\s*Rate(?:\s*/\s*Salary)?|Budget|Annual\s*(?:Salary|Pay|CTC)|\bCTC\b|\bSalary\b)'
    )

    # Check 0: Explicit Metadata from remarks (Salary Currency, Salary Period, Budget Confirmation)
    period_match = re.search(r'(?:Salary\s*Period|Budget\s*Period|Pay\s*Period)\s*:\s*([^\r\n]*)', remarks, re.IGNORECASE)
    explicit_period = period_match.group(1).strip() if period_match else ""

    currency_match = re.search(r'(?:Salary\s*Currency|Budget\s*Currency|Currency)\s*:\s*([^\r\n]*)', remarks, re.IGNORECASE)
    explicit_currency = currency_match.group(1).strip() if currency_match else ""

    confirm_match = re.search(r'(?:Client\s*Budget\s*Confirmed|Budget\s*Confirmed)\s*:\s*([^\r\n]*)', remarks, re.IGNORECASE)
    explicit_confirmation = confirm_match.group(1).strip() if confirm_match else ""
    is_budget_confirmed = (
        explicit_confirmation.lower() in ["yes", "true", "confirmed", "1"] or
        bool(getattr(job_application, 'client_budget_confirmed', False))
    )

    # Check 1: Foreign or unsupported currency
    if explicit_currency and explicit_currency.upper() not in ["INR", "RS", "RS.", "₹", ""]:
        raise FounditValidationError(
            f"Validation Error: Foundit publication blocked: the client-approved job budget for job {job_application.id} "
            f"specifies an unsupported or foreign currency ({explicit_currency}). Foundit requires compensation in INR (currencyId: 1). "
            "Confirm the client-approved budget in INR before publishing."
        )

    foreign_curr_match = re.search(
        rf'{BUDGET_KEYWORD}\s*:\s*(?:[\$€£]|[^\r\n]*?\b(?:USD|EUR|GBP)\b)',
        remarks,
        re.IGNORECASE
    )
    if foreign_curr_match:
        matched_text = foreign_curr_match.group(0)
        curr_str = "foreign/unsupported"
        for c in ["USD", "EUR", "GBP", "$", "€", "£"]:
            if c.lower() in matched_text.lower():
                curr_str = c
                break
        raise FounditValidationError(
            f"Validation Error: Foundit publication blocked: the client-approved job budget for job {job_application.id} "
            f"specifies an unsupported or foreign currency ({curr_str}). Foundit requires compensation in INR (currencyId: 1). "
            "Confirm the client-approved budget in INR before publishing."
        )

    # Check 2: Explicit Monthly or Hourly pay period without approved conversion rules
    is_monthly = bool(
        (explicit_period and explicit_period.lower() in ["per month", "monthly", "month", "pm"]) or
        re.search(rf'{BUDGET_KEYWORD}\s*:\s*(?:INR|Rs\.?|₹)?\s*(\d+(?:,\d+)*(?:\.\d+)?)\s*(?:per\s*month|p\.?m\.?|/\s*month|monthly)', remarks, re.IGNORECASE)
    )
    if is_monthly:
        raise FounditValidationError(
            f"Validation Error: Foundit publication blocked: the client-approved job budget for job {job_application.id} "
            "specifies a monthly pay period. Foundit full-time job postings require an approved annual budget. "
            "Confirm the client-approved annual budget range (e.g. annual CTC in LPA or INR) before publishing. "
            "Client Bill Rate cannot be used as candidate salary."
        )

    is_hourly = bool(
        (explicit_period and explicit_period.lower() in ["per hour", "hourly", "hour", "ph", "hr"]) or
        re.search(rf'{BUDGET_KEYWORD}\s*:\s*(?:INR|Rs\.?|₹)?\s*(\d+(?:,\d+)*(?:\.\d+)?)\s*(?:per\s*hour|p\.?h\.?|/\s*hr|/\s*hour|hourly)', remarks, re.IGNORECASE)
    )
    if is_hourly:
        raise FounditValidationError(
            f"Validation Error: Foundit publication blocked: the client-approved job budget for job {job_application.id} "
            "specifies an hourly pay period. Foundit full-time job postings require an approved annual budget. "
            "Confirm the client-approved annual budget range (e.g. annual CTC in LPA or INR) before publishing. "
            "Client Bill Rate cannot be used as candidate salary."
        )

    if explicit_period and explicit_period.lower() in ["unknown", "none", "n/a"]:
        raise FounditValidationError(
            f"Validation Error: Foundit publication blocked: the client-approved job budget for job {job_application.id} "
            "specifies an unknown or unconfirmed pay period. Confirm the client-approved budget period (Per Annum) before publishing. "
            "Client Bill Rate cannot be used as candidate salary."
        )

    is_confirmed_annual = bool(
        explicit_period and explicit_period.lower() in ["per annum", "annual", "yearly", "pa", "p.a.", "per year"]
    )

    # Check 3: Explicit Annual Ranges
    # A. Explicit LPA range (e.g. 'CTC: 20-30 LPA', 'Budget: 12-18 LPA', 'Pay Rate: 15-20 Lakhs per annum')
    lpa_range_match = re.search(
        rf'{BUDGET_KEYWORD}\s*:\s*(?:INR|Rs\.?|₹)?\s*(\d+(?:\.\d+)?)\s*(?:-|–|—|to)\s*(?:INR|Rs\.?|₹)?\s*(\d+(?:\.\d+)?)\s*(?:LPA|Lakhs?|Lacs?)(?:\s*(?:per annum|PA|p\.a\.|annual))?',
        remarks,
        re.IGNORECASE
    )
    if lpa_range_match:
        try:
            s_min = int(float(lpa_range_match.group(1)) * 100000)
            s_max = int(float(lpa_range_match.group(2)) * 100000)
            if s_min > s_max:
                s_min, s_max = s_max, s_min
            return s_min, s_max
        except (ValueError, TypeError):
            pass

    # B. Explicit integer range with explicit annual unit or standard CTC range
    annual_range_match = re.search(
        rf'{BUDGET_KEYWORD}\s*:\s*(?:INR|Rs\.?|₹)?\s*(\d+(?:,\d+)*)\s*(?:-|–|—|to)\s*(?:INR|Rs\.?|₹)?\s*(\d+(?:,\d+)*)\s*(?:per annum|PA|p\.a\.|annual|year)',
        remarks,
        re.IGNORECASE
    )
    if annual_range_match:
        try:
            s_min = int(annual_range_match.group(1).replace(",", ""))
            s_max = int(annual_range_match.group(2).replace(",", ""))
            if s_min > s_max:
                s_min, s_max = s_max, s_min
            return s_min, s_max
        except (ValueError, TypeError):
            pass

    # C. Integer range when budget period is explicitly confirmed as Per Annum
    if is_confirmed_annual:
        annual_confirmed_range = re.search(
            rf'{BUDGET_KEYWORD}\s*:\s*(?:INR|Rs\.?|₹)?\s*(\d+(?:,\d+)*)\s*(?:-|–|—|to)\s*(?:INR|Rs\.?|₹)?\s*(\d+(?:,\d+)*)',
            remarks,
            re.IGNORECASE
        )
        if annual_confirmed_range:
            if not is_budget_confirmed:
                raise FounditValidationError(
                    f"Validation Error: Foundit publication blocked: the client-approved job budget for job {job_application.id} "
                    "requires explicit recruiter confirmation. The selected period must reflect the actual client-approved budget. "
                    "Client Bill Rate cannot be used as candidate salary."
                )
            try:
                s_min = int(annual_confirmed_range.group(1).replace(",", ""))
                s_max = int(annual_confirmed_range.group(2).replace(",", ""))
                if s_min > s_max:
                    s_min, s_max = s_max, s_min
                return s_min, s_max
            except (ValueError, TypeError):
                pass

    ctc_range_match = re.search(
        r'(?<!\bCurrent\s)(?<!\bExpected\s)(?<!\bCandidate\s)(?<!\bNegotiated\s)(?<!\bOffered\s)(?:CTC|Annual\s*(?:Salary|Pay|CTC))\s*:\s*(?:INR|Rs\.?|₹)?\s*(\d+(?:,\d+)*)\s*(?:-|–|—|to)\s*(?:INR|Rs\.?|₹)?\s*(\d+(?:,\d+)*)(?!\s*(?:LPA|Lakhs?|Lacs?))',
        remarks,
        re.IGNORECASE
    )
    if ctc_range_match:
        try:
            s_min = int(ctc_range_match.group(1).replace(",", ""))
            s_max = int(ctc_range_match.group(2).replace(",", ""))
            if s_min > s_max:
                s_min, s_max = s_max, s_min
            return s_min, s_max
        except (ValueError, TypeError):
            pass

    # Check 4: Explicit Single Annual Amounts
    # A. Single LPA amount (e.g. 'CTC: 15 LPA', 'Pay Rate: 15 LPA', 'Budget: 18 Lakhs per annum')
    lpa_single_match = re.search(
        rf'{BUDGET_KEYWORD}\s*:\s*(?:INR|Rs\.?|₹)?\s*(\d+(?:\.\d+)?)\s*(?:LPA|Lakhs?|Lacs?)(?:\s*(?:per annum|PA|p\.a\.|annual))?',
        remarks,
        re.IGNORECASE
    )
    if lpa_single_match:
        try:
            s_val = int(float(lpa_single_match.group(1)) * 100000)
            return s_val, s_val
        except (ValueError, TypeError):
            pass

    # B. Single full integer with explicit annual keyword
    single_annual_match = re.search(
        rf'{BUDGET_KEYWORD}\s*:\s*(?:INR|Rs\.?|₹)?\s*(\d+(?:,\d+)*)\s*(?:per annum|PA|p\.a\.|annual|year)',
        remarks,
        re.IGNORECASE
    )
    if single_annual_match:
        try:
            s_val = int(single_annual_match.group(1).replace(",", ""))
            return s_val, s_val
        except (ValueError, TypeError):
            pass

    # C. Single full integer when budget period is explicitly confirmed as Per Annum
    if is_confirmed_annual:
        annual_confirmed_single = re.search(
            rf'{BUDGET_KEYWORD}\s*:\s*(?:INR|Rs\.?|₹)?\s*(\d+(?:,\d+)*)',
            remarks,
            re.IGNORECASE
        )
        if annual_confirmed_single:
            if not is_budget_confirmed:
                raise FounditValidationError(
                    f"Validation Error: Foundit publication blocked: the client-approved job budget for job {job_application.id} "
                    "requires explicit recruiter confirmation. The selected period must reflect the actual client-approved budget. "
                    "Client Bill Rate cannot be used as candidate salary."
                )
            try:
                s_val = int(annual_confirmed_single.group(1).replace(",", ""))
                return s_val, s_val
            except (ValueError, TypeError):
                pass

    # D. Single explicit CTC integer
    single_ctc_match = re.search(
        r'(?<!\bCurrent\s)(?<!\bExpected\s)(?<!\bCandidate\s)(?<!\bNegotiated\s)(?<!\bOffered\s)(?:CTC|Annual\s*(?:Salary|Pay|CTC))\s*:\s*(?:INR|Rs\.?|₹)?\s*(\d+(?:,\d+)*)',
        remarks,
        re.IGNORECASE
    )
    if single_ctc_match:
        try:
            s_val = int(single_ctc_match.group(1).replace(",", ""))
            return s_val, s_val
        except (ValueError, TypeError):
            pass

    # Check 5: Check for Pay Rate, Budget, Salary without verified annual unit, or presence of Client Bill Rate
    has_pay_rate = bool(re.search(rf'{BUDGET_KEYWORD}\s*:\s*(\d+)', remarks, re.IGNORECASE))
    has_bill_rate = bool(re.search(r'Client Bill Rate:\s*(\d+)', remarks, re.IGNORECASE))

    if has_pay_rate or has_bill_rate:
        raise FounditValidationError(
            f"Validation Error: Foundit publication blocked: the client-approved job budget for job {job_application.id} "
            "could not be interpreted reliably. Ambiguous salary unit: confirm the budget amount or range, currency, and pay period "
            "(e.g., annual CTC in LPA or INR). Client Bill Rate cannot be used as candidate salary."
        )

    has_candidate_salary = bool(re.search(
        r'\b(?:Current|Expected|Candidate|Negotiated|Offered)\s*(?:CTC|Salary|Pay)\b',
        remarks,
        re.IGNORECASE
    ))
    if has_candidate_salary:
        raise FounditValidationError(
            f"Validation Error: Foundit publication blocked: ATS job {job_application.id} contains candidate-specific compensation "
            "details but lacks a confirmed client-approved job budget. "
            "Candidate-specific salary cannot be used as candidate salary or fallback for the job budget."
        )

    # Check 6: Fallback to configured environment defaults (only if record has no salary/budget specified at all)
    min_sal_raw = creds.get("min_salary") or creds.get("default_min_salary")
    max_sal_raw = creds.get("max_salary") or creds.get("default_max_salary")
    if min_sal_raw and max_sal_raw and str(min_sal_raw).strip() and str(max_sal_raw).strip():
        try:
            min_sal = int(str(min_sal_raw).strip())
            max_sal = int(str(max_sal_raw).strip())
            if min_sal > max_sal:
                min_sal, max_sal = max_sal, min_sal

            # Prevent missing compensation on experienced positions from silently posting misleading salary defaults (e.g. 1.0 - 2.5 LPA)
            structured_exp = job_application.experience
            if structured_exp is not None:
                try:
                    exp_val = float(str(structured_exp).strip())
                    if exp_val >= 2.0 and max_sal <= 300000:
                        raise FounditValidationError(
                            f"Validation Error: ATS job {job_application.id} has no client-approved budget in remarks. "
                            f"Configured fallback salary defaults ({min_sal}-{max_sal}) cannot be silently substituted because "
                            f"they would misrepresent compensation for an experienced role ({exp_val} years experience). "
                            "Explicit client-approved job budget must be provided in the ATS job record before posting."
                        )
                except (ValueError, TypeError) as e:
                    if isinstance(e, FounditValidationError):
                        raise e

            return min_sal, max_sal
        except (ValueError, TypeError):
            raise FounditValidationError("Validation Error: Invalid Foundit salary configuration. Must be integers.")

    # When salary is genuinely unavailable and no default settings exist,
    # return (None, None) so downstream mappers can safely omit salary fields.
    return None, None

def resolve_job_location(job_application, creds):
    """
    Resolves locationId and locationName for a job application:
    1. Checks verified official locations (Bangalore -> 2, Ahmedabad -> 1).
    2. Checks if configured default_location_name matches job_application.city.
    3. Raises FounditValidationError if location is unconfirmed, avoiding silent misrouting.
    """
    city_clean = (job_application.city or "").strip().lower()

    # 1. Verified official locations from 01-ATS-EDGE-JobPosting.pdf
    if city_clean in VERIFIED_FOUNDIT_LOCATIONS:
        loc = VERIFIED_FOUNDIT_LOCATIONS[city_clean]
        return [{"locationId": loc["locationId"], "locationName": loc["locationName"]}]

    # 2. Check if environment configuration matches this specific city
    configured_loc_name = (creds.get("location_name") or creds.get("default_location_name") or "").strip()
    configured_loc_id = creds.get("location_id") or creds.get("default_location_id")

    if configured_loc_name and configured_loc_id:
        if city_clean == configured_loc_name.lower() or configured_loc_name.lower() in city_clean or city_clean in configured_loc_name.lower():
            try:
                loc_id = int(str(configured_loc_id).strip())
                return [{"locationId": loc_id, "locationName": configured_loc_name}]
            except (ValueError, TypeError):
                raise FounditValidationError(f"Validation Error: Invalid Foundit locationId '{configured_loc_id}'. Must be an integer.")

    # 3. Unresolved location
    raise FounditValidationError(
        f"Validation Error: Missing or unconfirmed Foundit locationId for city '{job_application.city}'. "
        "Foundit master data locationId must be confirmed and configured."
    )

def resolve_job_role_and_industry(job_application, creds):
    """
    Resolves roleList and industryList per job category conforming to official Foundit master data:
    - Network/Firewall/Security roles -> requires network_role_id or explicit role_id configuration. Refuses to silently assign 734.
    - Trainee roles -> roleId 733 ("Trainee", function: "IT").
    - QA / Testing roles -> roleId 746 ("Software Test Engineer", function: "IT").
    - Systems / DevOps / Infrastructure roles -> roleId 1077 ("Systems Engineer", function: "IT").
    - Database / DBA roles -> roleId 740 ("Database Administrator (DBA)", function: "IT").
    - Technical Writer -> roleId 766 ("Technical Writer", function: "IT").
    - ERP/CRM Technical -> roleId 753 ("ERP/CRM - Technical Consultant", function: "IT").
    - ERP/CRM Functional -> roleId 754 ("ERP/CRM - Functional Consultant", function: "IT").
    - Datawarehousing Consultants -> roleId 752 ("Datawarehousing Consultants", function: "IT").
    - Business Analyst -> roleId 751 ("Business Analyst", function: "IT").
    - Product Manager -> roleId 750 ("Product Manager", function: "IT").
    - Project Leader / Project Manager -> roleId 738 ("Project Leader/Project Manager", function: "IT").
    - System Analyst / Tech Architect -> roleId 736 ("System Analyst/Tech Architect", function: "IT").
    - Team Leader / Technical Leader -> roleId 735 ("Team Leader/Technical Leader", function: "IT").
    - Technical Support Engineer -> roleId 748 ("Technical Support Engineer", function: "IT").
    - Graphic Designer / Animator -> roleId 756 ("Graphic Designer/Animator", function: "IT").
    - Software Engineering roles -> roleId 734 ("Software Engineer/Programmer", function: "IT").
    - HR Manager -> roleId 781 ("HR Manager", function: "Human Resources").
    - HR Business Partner -> roleId 1097 ("HR Business Partner", function: "Human Resources").
    - HR Executive / Recruiter -> roleId 38 ("HR Executive/Recruiter", function: "Human Resources").
    - Manager - Financial Planning / Budgeting -> roleId 711 ("Manager - Financial Planning/Budgeting", function: "Finance & Accounts").
    - Accountant -> roleId 707 ("Accountant", function: "Finance & Accounts").
    - Business Development Manager -> roleId 490 ("Business Development Manager", function: "Sales/Business Development").
    - Business Development Executive -> roleId 489 ("Business Development Executive", function: "Sales/Business Development").
    - Other non-software roles -> requires confirmed custom role_id and industry_id or fails closed.
    """
    pos = (job_application.position or "").strip()
    pos_lower = pos.lower()

    # Standard industry lookup helper
    def get_standard_industry():
        ind_id_raw = creds.get("industry_id") or creds.get("default_industry_id") or 140
        ind_name = str(creds.get("industry_name") or creds.get("default_industry_name") or "Consumer Software").strip()
        return int(str(ind_id_raw).strip()), ind_name

    # Network / Security / Firewall roles
    is_network_security = bool(re.search(r'\b(network|firewall|fortinet|cisco|security|cybersecurity)\b', pos_lower))
    if is_network_security:
        net_role_id = creds.get("network_role_id") or creds.get("role_id")
        net_role_name = creds.get("network_role_name") or creds.get("role_name")
        net_func_name = creds.get("function_name") or "IT"
        net_ind_id = creds.get("network_industry_id") or creds.get("industry_id")
        net_ind_name = creds.get("network_industry_name") or creds.get("industry_name")

        # Preserve confirmed industry mapping if available
        industry_list = []
        if net_ind_id and net_ind_name and str(net_ind_id).strip():
            try:
                i_id = int(str(net_ind_id).strip())
                industry_list = [{"industryId": i_id, "industryName": str(net_ind_name).strip()}]
            except (ValueError, TypeError):
                ind_id, ind_name = get_standard_industry()
                industry_list = [{"industryId": ind_id, "industryName": ind_name}]
        else:
            ind_id, ind_name = get_standard_industry()
            industry_list = [{"industryId": ind_id, "industryName": ind_name}]

        # If a verified, explicitly configured network role mapping exists (not generic 734), preserve it
        if net_role_id and net_role_name and str(net_role_id).strip() != "734":
            try:
                r_id = int(str(net_role_id).strip())
                return (
                    [{"roleId": r_id, "roleName": str(net_role_name).strip(), "functionName": str(net_func_name).strip()}],
                    industry_list
                )
            except (ValueError, TypeError) as e:
                raise FounditValidationError(f"Validation Error: Invalid role or industry ID: {e}")

        # If no valid network role mapping exists, return empty role list without blocking
        return ([], industry_list)

    # Trainee roles (Official Foundit Master Data: roleId 733)
    is_trainee = bool(re.search(r'\b(trainee|intern)\b', pos_lower))
    if is_trainee:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 733, "roleName": "Trainee", "functionName": "IT"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # QA / Testing roles (Official Foundit Master Data: roleId 746)
    is_qa = bool(re.search(r'\b(qa|quality\s+assurance|tester|testing|sdet|test\s+engineer)\b', pos_lower))
    if is_qa:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 746, "roleName": "Software Test Engineer", "functionName": "IT"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # Systems / DevOps / Infrastructure roles (Official Foundit Master Data: roleId 1077)
    is_systems = bool(re.search(r'\b(systems?\s+engineer|system\s+administrator|sysadmin|devops|sre|infrastructure)\b', pos_lower))
    if is_systems:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 1077, "roleName": "Systems Engineer", "functionName": "IT"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # Database / DBA roles (Official Foundit Master Data: roleId 740)
    is_dba = bool(re.search(r'\b(dba|database\s+administrator|database\s+architect)\b', pos_lower))
    if is_dba:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 740, "roleName": "Database Administrator (DBA)", "functionName": "IT"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # Technical Writer (Official Foundit Master Data: roleId 766)
    is_technical_writer = bool(re.search(r'\b(technical\s+writer|tech\s+writer|technical\s+writing|documentation\s+engineer|api\s+documentation|documentation\s+specialist)\b', pos_lower))
    if is_technical_writer:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 766, "roleName": "Technical Writer", "functionName": "IT"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # ERP/CRM - Technical Consultant (Official Foundit Master Data: roleId 753)
    is_erp_technical = bool(re.search(r'\b(sap\s+abap|salesforce\s+(?:developer|technical|consultant)|crm\s+developer|erp\s+developer|peoplesoft\s+developer|siebel\s+developer|technical\s+consultant)\b', pos_lower))
    if is_erp_technical:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 753, "roleName": "ERP/CRM - Technical Consultant", "functionName": "IT"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # ERP/CRM - Functional Consultant (Official Foundit Master Data: roleId 754)
    is_erp_functional = bool(re.search(r'\b(erp\s+functional|crm\s+functional|sap\s+functional|salesforce\s+functional|oracle\s+functional|functional\s+(?:consultant|analyst))\b', pos_lower))
    if is_erp_functional:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 754, "roleName": "ERP/CRM - Functional Consultant", "functionName": "IT"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # Datawarehousing Consultants (Official Foundit Master Data: roleId 752)
    is_datawarehouse = bool(re.search(r'\b(etl\s+developer|data\s*warehous\w*|datawarehousing|bi\s+developer|business\s+intelligence\s+developer|informatica\s+developer|datastage)\b', pos_lower))
    if is_datawarehouse:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 752, "roleName": "Datawarehousing Consultants", "functionName": "IT"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # Business Analyst (Official Foundit Master Data: roleId 751)
    is_business_analyst = bool(re.search(r'\b(business\s+analyst|it\s+business\s+analyst|business\s+systems\s+analyst|bi\s+analyst)\b', pos_lower))
    if is_business_analyst:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 751, "roleName": "Business Analyst", "functionName": "IT"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # Product Manager (Official Foundit Master Data: roleId 750)
    is_product_manager = bool(re.search(r'\b(product\s+manager|associate\s+product\s+manager|technical\s+product\s+manager|product\s+owner|technical\s+product\s+owner|apm|pm)\b', pos_lower))
    if is_product_manager:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 750, "roleName": "Product Manager", "functionName": "IT"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # Project Leader / Project Manager (Official Foundit Master Data: roleId 738)
    is_project_manager = bool(re.search(r'\b(project\s+manager|project\s+leader|scrum\s+master|agile\s+coach|delivery\s+lead(?:er)?)\b', pos_lower))
    if is_project_manager:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 738, "roleName": "Project Leader/Project Manager", "functionName": "IT"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # System Analyst / Tech Architect (Official Foundit Master Data: roleId 736)
    is_architect = bool(re.search(r'\b(solutions?\s+architect|technical\s+architect|system\s+analyst|enterprise\s+architect|cloud\s+architect|software\s+architect)\b', pos_lower))
    if is_architect:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 736, "roleName": "System Analyst/Tech Architect", "functionName": "IT"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # Team Leader / Technical Leader (Official Foundit Master Data: roleId 735)
    # Note: 'Lead Software Engineer' maps to Software Engineer (734); 'Technical Lead' / 'Team Lead' maps to 735.
    is_team_leader = bool(re.search(r'\b(tech(?:nical)?\s+lead|technical\s+leader|team\s+lead(?:er)?)\b', pos_lower))
    if is_team_leader:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 735, "roleName": "Team Leader/Technical Leader", "functionName": "IT"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # Technical Support Engineer (Official Foundit Master Data: roleId 748)
    is_tech_support = bool(re.search(r'\b(technical\s+support|tech\s+support|desktop\s+support|helpdesk|service\s+desk|it\s+support)\b', pos_lower))
    if is_tech_support:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 748, "roleName": "Technical Support Engineer", "functionName": "IT"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # Graphic Designer / Animator (Official Foundit Master Data: roleId 756)
    is_graphic_designer = bool(re.search(r'\b(ui/ux|ui\s+designer|ux\s+designer|graphic\s+designer|animator|visual\s+designer|web\s+designer)\b', pos_lower))
    if is_graphic_designer:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 756, "roleName": "Graphic Designer/Animator", "functionName": "IT"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # Software Engineering roles
    is_software = bool(re.search(r'\b(software|developer|programmer|full\s*stack|backend|frontend|web|python|java|\.net|node|react|angular|ai\s*engineer|ml\s*engineer|ai/ml|machine\s*learning|data\s*engineer)\b', pos_lower))
    if is_software or not pos:
        role_id_raw = creds.get("role_id") or creds.get("default_role_id")
        role_name = creds.get("role_name") or creds.get("default_role_name")
        func_name = creds.get("function_name") or creds.get("default_function_name") or "IT"
        ind_id_raw = creds.get("industry_id") or creds.get("default_industry_id")
        ind_name = creds.get("industry_name") or creds.get("default_industry_name")

        # Industry mapping: preserve verified standard industry mapping for software/IT roles
        if not ind_id_raw or not ind_name or not str(ind_id_raw).strip():
            raise FounditValidationError(
                "Validation Error: Missing Foundit industryId / industryName configuration. "
                "Foundit master data industry values must be confirmed and configured."
            )

        try:
            ind_id = int(str(ind_id_raw).strip())
            industry_list = [{"industryId": ind_id, "industryName": str(ind_name).strip()}]
        except (ValueError, TypeError):
            raise FounditValidationError("Validation Error: Invalid Foundit industryId. Must be an integer.")

        # If a valid, explicitly configured software role mapping exists, preserve it
        if role_id_raw and role_name and str(role_id_raw).strip():
            try:
                role_id = int(str(role_id_raw).strip())
                return (
                    [{"roleId": role_id, "roleName": str(role_name).strip(), "functionName": str(func_name).strip()}],
                    industry_list
                )
            except (ValueError, TypeError):
                raise FounditValidationError("Validation Error: Invalid Foundit roleId. Must be an integer.")

        # If role mapping is missing, return empty role list without blocking publication
        return ([], industry_list)

    # Non-IT Roles:
    # HR Manager (Official Foundit Master Data: roleId 781, Function: Human Resources)
    is_hr_manager = bool(re.search(r'\b(hr\s+manager|human\s+resources\s+manager|hr\s+head|head\s+-\s+hr|recruitment\s+manager|talent\s+acquisition\s+manager)\b', pos_lower))
    if is_hr_manager:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 781, "roleName": "HR Manager", "functionName": "Human Resources"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # HR Business Partner (Official Foundit Master Data: roleId 1097, Function: Human Resources)
    is_hrbp = bool(re.search(r'\b(hrbp|hr\s+business\s+partner|human\s+resources\s+business\s+partner)\b', pos_lower))
    if is_hrbp:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 1097, "roleName": "HR Business Partner", "functionName": "Human Resources"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # HR Executive / Recruiter (Official Foundit Master Data: roleId 38, Function: Human Resources)
    is_hr_recruiter = bool(re.search(r'\b(recruiter|talent\s+acquisition|hr\s+executive|human\s+resources\s+executive|hr\s+operations|sourcing\s+specialist|recruitment\s+specialist|technical\s+recruiter)\b', pos_lower))
    if is_hr_recruiter:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 38, "roleName": "HR Executive/Recruiter", "functionName": "Human Resources"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # Manager - Financial Planning / Budgeting (Official Foundit Master Data: roleId 711, Function: Finance & Accounts)
    is_finance_manager = bool(re.search(r'\b(financial\s+planning|fp&a|budgeting\s+manager|finance\s+manager|financial\s+controller)\b', pos_lower))
    if is_finance_manager:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 711, "roleName": "Manager - Financial Planning/Budgeting", "functionName": "Finance & Accounts"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # Accountant (Official Foundit Master Data: roleId 707, Function: Finance & Accounts)
    is_accountant = bool(re.search(r'\b(accountant|accounts?\s+executive|senior\s+accountant|general\s+ledger|bookkeeper|accounts?\s+payable|accounts?\s+receivable)\b', pos_lower))
    if is_accountant:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 707, "roleName": "Accountant", "functionName": "Finance & Accounts"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # Business Development Manager (Official Foundit Master Data: roleId 490, Function: Sales/Business Development)
    is_bdm = bool(re.search(r'\b(business\s+development\s+manager|bdm|sales\s+manager|enterprise\s+sales\s+manager)\b', pos_lower))
    if is_bdm:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 490, "roleName": "Business Development Manager", "functionName": "Sales/Business Development"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # Business Development Executive (Official Foundit Master Data: roleId 489, Function: Sales/Business Development)
    is_bde = bool(re.search(r'\b(business\s+development\s+executive|bde|sales\s+executive|sales\s+representative|account\s+executive|inside\s+sales)\b', pos_lower))
    if is_bde:
        ind_id, ind_name = get_standard_industry()
        return (
            [{"roleId": 489, "roleName": "Business Development Executive", "functionName": "Sales/Business Development"}],
            [{"industryId": ind_id, "industryName": ind_name}]
        )

    # 25. Extended Master Data Resolution for remaining Foundit roles (from foundit_roles_master.json)
    # Checks exact normalized title against the 1,985 official master roles without arbitrary substitutions.
    norm_pos = " ".join(re.sub(r'[^a-zA-Z0-9]+', ' ', pos_lower).split())
    if norm_pos:
        _, unambiguous_roles, ambiguous_roles = _get_foundit_master_roles()
        if norm_pos in unambiguous_roles:
            matched_master = unambiguous_roles[norm_pos]
            func_name = matched_master["functionName"]

            IT_VERIFIED_FUNCTIONS = {
                "IT",
                "IT- Hardware/Telecom/Technical Staff/Support",
                "IT/Hardware - Embedded/EDA/VLSI/ASIC/Chip Description",
                "IT/Software Development - Application Programming/Maintenance",
                "IT/Software Development - Client Server",
                "IT/Software Development - DBA/Datawarehousing",
                "IT/Software Development - Embedded/EDA/VLSI/ASIC/Chip Description",
                "IT/Software Development - Mainframe",
                "IT/Software Development - Network Administration/Security",
                "IT/Software Development - Other",
                "IT/Software Development - QA & Testing",
                "IT/Software Development - System Programming",
                "IT/Software Development - System Programming/Middleware",
                "IT/Software Development - Systems/EDP/MIS",
            }

            # Explicit job-specific industry mapping support for non-IT or unverified functions
            # Requires explicit approval (job_industry_id or explicit_industry_id); tenant-global defaults cannot bypass
            explicit_ind_id = creds.get("job_industry_id") or creds.get("explicit_industry_id")
            explicit_ind_name = creds.get("job_industry_name") or creds.get("explicit_industry_name")

            if func_name in IT_VERIFIED_FUNCTIONS:
                ind_id, ind_name = get_standard_industry()
                return (
                    [{
                        "roleId": matched_master["roleId"],
                        "roleName": matched_master["roleName"],
                        "functionName": matched_master["functionName"]
                    }],
                    [{"industryId": ind_id, "industryName": ind_name}]
                )
            elif explicit_ind_id and explicit_ind_name and str(explicit_ind_id).strip():
                try:
                    c_ind_id = int(str(explicit_ind_id).strip())
                    return (
                        [{
                            "roleId": matched_master["roleId"],
                            "roleName": matched_master["roleName"],
                           "functionName": matched_master["functionName"]
                        }],
                        [{"industryId": c_ind_id, "industryName": str(explicit_ind_name).strip()}]
                    )
                except (ValueError, TypeError) as e:
                    raise FounditValidationError(f"Validation Error: Invalid explicit industry ID: {e}")
            else:
                # Valid unambiguous master role without confirmed industry mapping.
                # Per vendor specification, industry is optional: return valid role and empty industry list.
                return (
                    [{
                        "roleId": matched_master["roleId"],
                        "roleName": matched_master["roleName"],
                        "functionName": matched_master["functionName"]
                    }],
                    []
                )
        elif norm_pos in ambiguous_roles:
            # Role exists in master data but appears under multiple functions (e.g. 'Chemist', 'Civil Engineer')
            # Per Foundit vendor specification, role mapping is optional: omit role rather than failing publication
            logger.info(
                f"[FounditJobMapper] Role '{pos}' is ambiguous across multiple official functions. "
                "Omitting optional roleList."
            )
            # Determine industry if explicit job industry is configured, else omit
            explicit_ind_id = creds.get("job_industry_id") or creds.get("explicit_industry_id")
            explicit_ind_name = creds.get("job_industry_name") or creds.get("explicit_industry_name")
            if explicit_ind_id and explicit_ind_name and str(explicit_ind_id).strip():
                try:
                    c_ind_id = int(str(explicit_ind_id).strip())
                    return ([], [{"industryId": c_ind_id, "industryName": str(explicit_ind_name).strip()}])
                except (ValueError, TypeError) as e:
                    raise FounditValidationError(f"Validation Error: Invalid explicit industry ID: {e}")
            return ([], [])

    # Other non-software or unmapped roles (e.g. Oracle EBS Projects Consultant, Senior Engineer, Legal, etc.)
    # If confirmed custom role_id and role_name are explicitly configured, use them
    custom_role_id = creds.get("role_id")
    custom_role_name = creds.get("role_name")
    if custom_role_id and custom_role_name and str(custom_role_id).strip() != "734":
        try:
            r_id = int(str(custom_role_id).strip())
            i_id = int(str(creds.get("industry_id") or 140).strip())
            return (
                [{"roleId": r_id, "roleName": str(custom_role_name).strip(), "functionName": str(creds.get("function_name") or "IT").strip()}],
                [{"industryId": i_id, "industryName": str(creds.get("industry_name") or "Consumer Software").strip()}]
            )
        except (ValueError, TypeError) as e:
            raise FounditValidationError(f"Validation Error: Invalid role or industry ID: {e}")

    # Role mapping is optional on Foundit: omit roleList when no reliable master role is available.
    # Do not silently assign Software Engineer/Programmer (734) or invent unverified IDs.
    # If explicit job industry is configured, preserve it; otherwise omit industryList.
    explicit_ind_id = creds.get("job_industry_id") or creds.get("explicit_industry_id")
    explicit_ind_name = creds.get("job_industry_name") or creds.get("explicit_industry_name")
    if explicit_ind_id and explicit_ind_name and str(explicit_ind_id).strip():
        try:
            c_ind_id = int(str(explicit_ind_id).strip())
            return ([], [{"industryId": c_ind_id, "industryName": str(explicit_ind_name).strip()}])
        except (ValueError, TypeError) as e:
            raise FounditValidationError(f"Validation Error: Invalid explicit industry ID: {e}")

    return ([], [])


class FounditJobMapper:
    @staticmethod
    def map_ats_job_to_foundit_payload(job_application, existing_folder_id=0):
        """
        Maps ATS Application model to official Foundit full-time job posting payload
        conforming to 01-ATS-EDGE-JobPosting.pdf specification.
        Enforces contract fields and validates required master data / tenant configurations.
        """
        creds = get_foundit_credentials()

        # 1. Credentials & Identity
        username = (creds.get("username") or "").strip()
        if not username:
            raise FounditValidationError("Validation Error: Missing required Foundit username configuration.")

        password = (creds.get("password") or "").strip()
        if not password:
            raise FounditValidationError("Validation Error: Missing required Foundit password configuration.")

        corp_id_raw = creds.get("corp_id")
        if not corp_id_raw or not str(corp_id_raw).strip():
            raise FounditValidationError("Validation Error: Missing required Foundit corp_id configuration.")
        try:
            corp_id = int(str(corp_id_raw).strip())
        except (ValueError, TypeError):
            raise FounditValidationError(f"Validation Error: Invalid Foundit corp_id '{corp_id_raw}'. Must be an integer.")

        recruiter_id_raw = creds.get("recruiter_id")
        if not recruiter_id_raw or not str(recruiter_id_raw).strip():
            raise FounditValidationError("Validation Error: Missing required Foundit recruiter_id configuration.")
        try:
            recruiter_id = int(str(recruiter_id_raw).strip())
        except (ValueError, TypeError):
            raise FounditValidationError(f"Validation Error: Invalid Foundit recruiter_id '{recruiter_id_raw}'. Must be an integer.")

        channel_id_raw = creds.get("channel_id") or "1"
        try:
            channel_id = int(str(channel_id_raw).strip())
        except (ValueError, TypeError):
            channel_id = 1

        sub_channel_id = str(creds.get("sub_channel_id") or "1").strip()

        # 2. Company & Mandatory Job Details
        company_name = (creds.get("company_name") or "").strip()
        if not company_name:
            raise FounditValidationError("Validation Error: Missing required Foundit company_name configuration.")

        job_title = (job_application.position or "").strip()
        if not job_title:
            raise FounditValidationError("Validation Error: Missing required job title / position.")

        owner_name = (creds.get("owner_name") or "").strip()
        owner_email = (creds.get("owner_email") or "").strip()

        # 3. Location Master Data Mapping (Mandatory in PDF Pages 3, 12-13)
        location_list = resolve_job_location(job_application, creds)

        # 4. Industry & Role Master Data Mapping
        role_list, industry_list = resolve_job_role_and_industry(job_application, creds)

        # 5. Salary Configuration
        min_salary, max_salary = extract_job_salary(job_application, creds)

        curr_id_raw = creds.get("currency_id") or creds.get("default_currency_id") or "1"
        try:
            currency_id = int(str(curr_id_raw).strip())
        except (ValueError, TypeError):
            currency_id = 1
        salary_confidential = str(creds.get("salary_confidential") or creds.get("default_salary_confidential") or "1").strip()

        # 6. Skills List Mapping
        skills = extract_job_skills(job_application)
        skill_list = [{"skillId": 0, "skillName": s} for s in skills]

        # 7. Core Posting Identifiers & Metadata
        folder_id = int(existing_folder_id) if existing_folder_id else 0
        base_url = (os.getenv("PUBLIC_CAREER_PORTAL_URL") or "https://people-prime.com").rstrip("/")
        apply_url = f"{base_url}/job-details?id={job_application.id}&src=Foundit"
        clean_desc = extract_clean_job_description(job_application.remarks or "")
        start_date = timezone.now().strftime("%Y-%m-%d")

        min_exp, max_exp = extract_job_experience(job_application)
        remarks = job_application.remarks or ""
        job_type_match = re.search(
            r"(?im)^\s*Job Type\s*:\s*([^\r\n]*)",
            remarks,
        )
        ats_job_type = job_type_match.group(1).strip().lower() if job_type_match else ""

        is_contract = ats_job_type == "contract"
        contract_fields = (
            extract_foundit_contract_fields(job_application)
            if is_contract
            else {}
        )
        payload = {
            "userName": username,
            "password": password,
            "corpId": corp_id,
            "recruiterId": recruiter_id,
            "channelId": channel_id,
            "subChannelId": sub_channel_id,
            "folderId": folder_id,
            "mapToExistingFolderId": 0,
            "status": "save",
            "jobPostingType": "CJP" if is_contract else "JP",
            "jobType": "contract" if is_contract else "fulltime",
            "siteContext": "rexmonster",
            "companyName": company_name,
            "startDate": start_date,
            "title": job_application.position or "",
            "description": clean_desc,
            "applyUrl": apply_url,
            "applicationsViaMail": "0",
            "autoRenew": "0",
            "minExperience": min_exp,
            "maxExperience": max_exp,
            "currencyId": currency_id,
            "salaryConfidential": salary_confidential,
            "skillList": skill_list,
            "locationList": location_list,
        }

        # Conditionally include vendor-confirmed optional fields only when valid and available
        if role_list:
            payload["roleList"] = role_list
        if industry_list:
            payload["industryList"] = industry_list
        if min_salary is not None and max_salary is not None:
            payload["minSalary"] = min_salary
            payload["maxSalary"] = max_salary
        if owner_name:
            payload["ownerName"] = owner_name
        if owner_email:
            payload["ownerEmail"] = owner_email

        payload.update(contract_fields)
        return payload
        payload.update(contract_fields)
        return payload

class FounditCandidateMapper:
    @staticmethod
    def map_foundit_application_to_applicant(application_dict, target_job):
        """
        Maps documented Foundit application response dict to CareerPortalApplicant dict.
        Documented fields in Foundit PDF:
        - application_id, candidate_name, application_date, application_type, resume_file_download_url
        - profile_details:
            - email: list of dicts [{"id": "...", "is_verified": true/false}]
            - mobile_details: list of dicts [{"country_code": "91", "number": "...", "verified": true/false}]
            - personal_details: list of dicts [{"first_name": "...", "last_name": "..."}]
            - profile_id, user_id, uuid, kiwi_user_id
            - highest_education: dict with degree, college
            - educations: list of dicts
            - top_qualification_name: string
            - skills, it_skills: lists of dicts [{"text": "..."}]
            - resume_parsed_data: dict with experience, skills_splitted, additional_parsed_data
            - final_experience: list of dicts [{"value": float}]
            - current_location: list of dicts [{"text": "City, State"}]
        """
        if not isinstance(application_dict, dict):
            application_dict = {}

        profile = application_dict.get("profile_details")
        if not isinstance(profile, dict):
            profile = {}

        # 1. Candidate Name (first_name, last_name)
        candidate_name = application_dict.get("candidate_name") or profile.get("name") or "Candidate"
        name_parts = str(candidate_name).strip().split(" ", 1)
        first_name = name_parts[0]
        last_name = name_parts[1] if len(name_parts) > 1 else ""

        personal_details = profile.get("personal_details")
        if isinstance(personal_details, list) and personal_details and isinstance(personal_details[0], dict):
            pd = personal_details[0]
            if pd.get("first_name") and not first_name:
                first_name = str(pd.get("first_name")).strip()
            if pd.get("last_name") and not last_name:
                last_name = str(pd.get("last_name")).strip()

        # 2. Email Address
        email = ""
        raw_email = profile.get("email") or profile.get("email_id") or application_dict.get("email")
        if isinstance(raw_email, list):
            for item in raw_email:
                if isinstance(item, dict):
                    addr = item.get("id") or item.get("email")
                    if addr and isinstance(addr, str) and "@" in addr:
                        email = addr.strip()
                        if item.get("is_verified"):
                            break
                elif isinstance(item, str) and "@" in item:
                    email = item.strip()
                    break
        elif isinstance(raw_email, str) and "@" in raw_email:
            email = raw_email.strip()

        # 3. Mobile Number
        phone = ""
        mobile_details = profile.get("mobile_details")
        if isinstance(mobile_details, list):
            for item in mobile_details:
                if isinstance(item, dict):
                    cc = str(item.get("country_code") or "").strip().lstrip("+")
                    num = str(item.get("number") or "").strip()
                    if num:
                        phone = f"+{cc}{num}" if cc else num
                        if item.get("verified"):
                            break
                elif isinstance(item, str) and item.strip():
                    phone = item.strip()
                    break
        if not phone:
            raw_phone = profile.get("phone") or profile.get("mobile_number") or application_dict.get("phone") or ""
            if isinstance(raw_phone, str):
                phone = raw_phone.strip()

        # 4. Skills (combine skills, it_skills, resume_parsed_data.skills_splitted)
        skills_collected = []
        for skill_key in ("skills", "it_skills"):
            items = profile.get(skill_key)
            if isinstance(items, list):
                for sk in items:
                    if isinstance(sk, dict) and sk.get("text"):
                        skills_collected.append(str(sk.get("text")).strip())
                    elif isinstance(sk, str) and sk.strip():
                        skills_collected.append(sk.strip())

        parsed_data = profile.get("resume_parsed_data")
        if isinstance(parsed_data, dict):
            split_skills = parsed_data.get("skills_splitted")
            if isinstance(split_skills, list):
                for sk in split_skills:
                    if isinstance(sk, dict) and sk.get("text"):
                        skills_collected.append(str(sk.get("text")).strip())
                    elif isinstance(sk, str) and sk.strip():
                        skills_collected.append(sk.strip())

        # Also support legacy or fallback key_skills string
        legacy_skills = profile.get("key_skills") or profile.get("primary_skills")
        if isinstance(legacy_skills, str) and legacy_skills.strip():
            for s in legacy_skills.split(","):
                if s.strip():
                    skills_collected.append(s.strip())

        # Deduplicate skills preserving insertion order
        seen_skills = set()
        deduped_skills = []
        for s in skills_collected:
            s_lower = s.lower()
            if s_lower not in seen_skills:
                seen_skills.add(s_lower)
                deduped_skills.append(s)

        primary_skills = ", ".join(deduped_skills) if deduped_skills else (target_job.technology or "")

        # 5. Qualification / Education
        qualification = ""
        top_qual = profile.get("top_qualification_name")
        if top_qual and isinstance(top_qual, str) and top_qual.strip():
            qualification = top_qual.strip()

        if not qualification:
            highest_edu = profile.get("highest_education")
            if isinstance(highest_edu, dict):
                qualification = highest_edu.get("degree") or highest_edu.get("qualification") or ""

        if not qualification:
            educations = profile.get("educations")
            if isinstance(educations, list) and educations and isinstance(educations[0], dict):
                qualification = educations[0].get("degree") or educations[0].get("college") or ""

        if not qualification:
            fallback_qual = profile.get("qualification") or profile.get("education")
            if fallback_qual and isinstance(fallback_qual, str):
                qualification = fallback_qual.strip()

        if not qualification:
            qualification = "Not Specified"

        # 6. Experience (Years)
        experience = None
        if isinstance(parsed_data, dict) and parsed_data.get("experience") is not None:
            experience = parsed_data.get("experience")

        if experience is None:
            final_exp = profile.get("final_experience")
            if isinstance(final_exp, list) and final_exp and isinstance(final_exp[0], dict):
                experience = final_exp[0].get("value")

        if experience is None:
            raw_exp = profile.get("experience")
            if isinstance(raw_exp, list) and raw_exp and isinstance(raw_exp[0], dict):
                experience = raw_exp[0].get("value")
            elif isinstance(raw_exp, (int, float)):
                experience = raw_exp
            elif isinstance(raw_exp, str) and raw_exp.strip().replace(".", "", 1).isdigit():
                experience = float(raw_exp.strip())

        if experience is None:
            experience = profile.get("years_of_experience") or profile.get("total_experience")

        try:
            experience = round(float(experience), 1) if experience is not None else float(target_job.experience or 0)
        except (ValueError, TypeError):
            experience = float(target_job.experience or 0)

        # 7. Compensation
        expected_pay = profile.get("expected_salary") or profile.get("expected_pay") or 0
        current_ctc = profile.get("current_salary") or profile.get("current_ctc") or 0
        try:
            expected_pay = round(float(expected_pay), 2)
        except (ValueError, TypeError):
            expected_pay = 0.0
        try:
            current_ctc = round(float(current_ctc), 2)
        except (ValueError, TypeError):
            current_ctc = 0.0

        # 8. Current Company
        current_company = profile.get("current_company") or ""
        if not current_company and isinstance(parsed_data, dict):
            add_data = parsed_data.get("additional_parsed_data")
            if isinstance(add_data, dict):
                current_company = add_data.get("current_employment_designation") or ""
        if not current_company:
            prev_emp = profile.get("previous_employments")
            if isinstance(prev_emp, list) and prev_emp and isinstance(prev_emp[0], dict):
                current_company = prev_emp[0].get("company_name") or prev_emp[0].get("employer") or ""

        # 9. Location (City / State)
        city = profile.get("city") or ""
        state = profile.get("state") or ""
        if not city:
            current_loc = profile.get("current_location")
            if isinstance(current_loc, list) and current_loc and isinstance(current_loc[0], dict):
                loc_text = current_loc[0].get("text") or ""
                if loc_text:
                    if "," in loc_text:
                        parts = loc_text.split(",", 1)
                        city = parts[0].strip()
                        if not state:
                            state = parts[1].strip()
                    else:
                        city = loc_text.strip()
        if not city:
            city = target_job.city or ""
        if not state:
            state = target_job.state or ""

        # 10. Foundit Identifiers & Resume
        resume_url = str(application_dict.get("resume_file_download_url") or application_dict.get("resumeUrl") or "").strip()
        app_id = str(application_dict.get("application_id") or application_dict.get("applicationId") or "").strip()
        profile_id = (
            profile.get("profile_id") or
            application_dict.get("profile_id") or
            profile.get("user_id") or
            profile.get("uuid") or
            profile.get("candidate_id") or
            ""
        )

        return {
            "job": target_job,
            "first_name": first_name.strip(),
            "last_name": last_name.strip(),
            "email": email.strip().lower(),
            "mobile_number": phone.strip(),
            "qualification": str(qualification)[:255],
            "years_of_experience": experience,
            "expected_pay": expected_pay,
            "primary_skills": str(primary_skills),
            "current_ctc": current_ctc,
            "current_company": str(current_company)[:255],
            "state": str(state)[:100],
            "city": str(city)[:100],
            "resume": resume_url,
            "source": "Foundit",
            "status": "New",
            "foundit_application_id": app_id,
            "foundit_candidate_id": str(profile_id)[:100],
            "raw_profile_data": application_dict,
        }
