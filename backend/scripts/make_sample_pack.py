"""Builds the "Load sample policy pack" PDFs (fictional company, no real data).

    uv run python scripts/make_sample_pack.py

Writes frontend/public/sample-pack/*.pdf. Three files, because a guest can upload three.
Each policy has two pages, so answers show page citations ("Open page 2").
Larkspur Systems is a made-up company (the owner approved fictional policies, 2026-12-11).
"""

import sys
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests.samples import text_pdf_bytes  # stdlib-only PDF writer

OUT = Path(__file__).resolve().parents[2] / "frontend" / "public" / "sample-pack"

POLICIES: dict[str, list[str]] = {
    "Larkspur_Leave_Policy.pdf": [
        """LARKSPUR SYSTEMS - LEAVE POLICY (fictional sample)
Version 3.1, effective 1 April 2026. Owner: People Team.

1. Who this covers
This policy covers all permanent and fixed-term employees of Larkspur Systems.
Contractors follow the terms of their own contract.

2. Annual leave
Full-time employees get 24 working days of paid annual leave per calendar year.
Part-time employees get annual leave in proportion to their contracted hours.
New joiners earn leave from their first day, at 2 working days per full month.
Up to 5 unused days may be carried over to the next year. Carried-over days
must be used by 31 March, or they lapse.

3. How to request annual leave
Request leave in the HR portal at least 10 working days before it starts.
Your line manager approves or declines within 3 working days.
Leave of more than 10 consecutive working days also needs your department head's approval.
During the year-end freeze (15-31 December), only 5 days of leave are approved per team at once.""",
        """4. Sick leave
Employees get 12 working days of paid sick leave per year.
Tell your line manager before 10:00 on the first day of absence.
For absences longer than 3 consecutive working days, upload a doctor's note to the HR portal.
Unused sick leave cannot be carried over or paid out.

5. Parental leave
The primary caregiver gets 26 weeks of paid parental leave.
The secondary caregiver gets 4 weeks of paid parental leave,
to be taken within 6 months of the birth or adoption.
Give the People Team at least 8 weeks' notice of the planned start date.

6. Bereavement leave
Employees get 5 working days of paid bereavement leave for an immediate family member,
and 2 working days for other relatives. No documents are needed.

7. Unpaid leave
Unpaid leave of up to 30 calendar days per year may be granted by your department head.
Requests must be made at least 4 weeks in advance.

8. Questions
Contact the People Team through the HR portal.""",
    ],
    "Larkspur_Travel_and_Expenses_Policy.pdf": [
        """LARKSPUR SYSTEMS - TRAVEL AND EXPENSES POLICY (fictional sample)
Version 2.4, effective 1 January 2026. Owner: Finance.

1. Approval before travel
All business travel must be approved by your line manager before you book.
International travel also needs approval from the Finance Director.
Book travel at least 14 days ahead where possible.

2. Flights
Economy class is used for flights under 6 hours.
Premium economy may be booked for flights of 6 hours or more.
Business class is allowed only with written approval from the Chief Executive.

3. Hotels
The nightly hotel limit is 9,000 rupees in metro cities and 6,000 rupees elsewhere,
including taxes. Stays above the limit need Finance approval before booking.

4. Meals and daily allowance
The daily meal allowance is 2,500 rupees on travel days.
Alcohol is never reimbursed.""",
        """5. Local transport
Use public transport or app-based cabs. Self-drive mileage is paid at 12 rupees per km.
Keep receipts for every cab ride over 300 rupees.

6. Claiming expenses
Submit expense claims in the finance portal within 30 days of returning from the trip.
Attach an itemised receipt for every expense over 500 rupees.
Claims submitted after 60 days are not reimbursed.
Approved claims are paid with the next monthly salary.

7. Corporate card
Employees who travel more than 6 times a year may apply for a corporate card.
Personal spending on the corporate card is not allowed and must be repaid within 7 days.

8. Lost receipts
If a receipt is lost, fill in the missing-receipt form. It can be used at most twice a year.

9. Questions
Contact the Finance team through the finance portal.""",
    ],
    "Larkspur_Hybrid_Work_Policy.pdf": [
        """LARKSPUR SYSTEMS - HYBRID WORK POLICY (fictional sample)
Version 1.2, effective 1 June 2026. Owner: People Team.

1. Who this covers
This policy covers employees whose roles have been marked as hybrid-eligible
by their department head. Roles that need on-site equipment are not eligible.

2. Office days
Hybrid employees work from the office at least 2 days a week.
Each team picks one shared anchor day, when everyone is in the office.
Remote days must be agreed with your line manager in advance.

3. Home setup
Larkspur provides a laptop, a monitor and a headset.
A one-time home office allowance of 15,000 rupees is paid after you finish
the home workspace safety checklist in the HR portal.
A monthly internet allowance of 1,000 rupees is paid with salary.""",
        """4. Working from a temporary location
You may work from a temporary location in India, other than your registered home address,
for up to 15 working days per calendar year.
Request it in the HR portal at least 5 working days in advance, with the address and dates.
It needs approval from your line manager and from IT Security.
Working from outside India is not allowed under this policy.

5. Availability
Hybrid employees are available during core hours, 11:00 to 16:00, on every working day.
Keep your calendar and chat status up to date.

6. Security
Use the company VPN on every network outside the office.
Do not work from public places where others can see your screen.
Report a lost or stolen device to IT Security within 1 hour.

7. Changes to hybrid status
Your department head may change your hybrid status with 30 days' written notice.

8. Questions
Contact the People Team through the HR portal.""",
    ],
}


def wrap(page: str) -> str:
    lines: list[str] = []
    for line in page.split("\n"):
        lines.extend(textwrap.wrap(line, 92) or [""])
    return "\n".join(lines)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, pages in POLICIES.items():
        data = text_pdf_bytes([wrap(p) for p in pages])
        (OUT / name).write_bytes(data)
        print(f"{OUT / name} ({len(data)} bytes, {len(pages)} pages)")


if __name__ == "__main__":
    main()
