"""Demo organisation and a scripted meeting (stdlib only). All addresses are under example.com, which is
reserved by IANA and has no mail servers, so nothing here can reach a real mailbox. (A ".test" domain would be
more obviously fake but the login form's e-mail validator rejects it as a reserved name.)"""

DEPARTMENTS = ["Engineering", "Product", "Operations"]

# key, code, name, email, designation, department, manager key, system role (None = directory entry only)
EMPLOYEES = [
    ("anita", "DEMO001", "Anita Rao", "anita.rao@demo.example.com", "Engineering Manager", "Engineering", None, "MANAGER"),
    ("rahul_v", "DEMO002", "Rahul Verma", "rahul.verma@demo.example.com", "Hardware Engineer", "Engineering", "anita", "EMPLOYEE"),
    ("priya", "DEMO003", "Priya Nair", "priya.nair@demo.example.com", "Software Engineer", "Engineering", "anita", "EMPLOYEE"),
    ("vikram", "DEMO004", "Vikram Shah", "vikram.shah@demo.example.com", "QA Engineer", "Engineering", "anita", None),
    ("meera", "DEMO005", "Meera Iyer", "meera.iyer@demo.example.com", "Product Manager", "Product", None, None),
    # a second Rahul on purpose: "Rahul" alone must never be resolved by guessing
    ("rahul_m", "DEMO006", "Rahul Mehta", "rahul.mehta@demo.example.com", "Operations Lead", "Operations", None, None),
]

PROJECT = {"name": "Homingo Smart Lock", "code": "HOMINGO", "department": "Engineering",
           "members": ["anita", "rahul_v", "priya", "vikram", "meera"]}

MEETING_TITLE = "Homingo Hardware Sprint Review (demo)"
PARTICIPANTS = ["anita", "rahul_v", "priya", "vikram", "meera"]

# (speaker key, text). Covers: two clear assignments, one ambiguous owner, one suggestion, one confirmed
# decision, one disagreement, and an open question.
SCRIPT = [
    ("anita", "Good morning everyone, let's start the Homingo hardware sprint review."),
    ("meera", "Customers are asking for the matte finish. Are we going ahead with it for the first batch?"),
    ("anita", "Yes. We are going ahead with the matte finish for the first batch. That is decided."),
    ("anita", "Rahul Verma, please send the revised PCB order to the supplier by tomorrow."),
    ("rahul_v", "Sure, I will send the revised PCB order to the supplier by tomorrow."),
    ("anita", "Priya, can you fix the OTA update crash before the end of next week?"),
    ("priya", "Yes, I will take the OTA crash fix and finish it by the end of next week."),
    ("anita", "Someone should also check the packaging samples when they arrive."),
    ("meera", "Maybe Rahul could look at the samples, I am not sure who has time."),
    ("vikram", "We could consider switching to a cheaper battery supplier at some point."),
    ("anita", "Maybe, but we are not deciding that today."),
    ("vikram", "I think we should ship the first batch on the thirtieth."),
    ("priya", "That is too early. QA needs at least another week, I do not agree with the thirtieth."),
    ("anita", "We will come back to the shipping date next sprint. Who is checking the certification timeline?"),
    ("meera", "I do not know yet. Let's park that question."),
    ("anita", "Thanks all, that is the end of the review."),
]
SECONDS_PER_LINE = 6.0
