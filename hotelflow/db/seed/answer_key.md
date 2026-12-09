# Demo policy PDFs: answer key

Ground truth for the coverage judge (BR-61, AC-12) and the policy-answer evals (AC-04).
The PDFs hold no prices, room counts or room types (BR-60). Check-in/checkout times and the
cancellation cutoff are also left to the database (BR-02, BR-32); the PDFs say "shown on your
booking confirmation".

Regenerate with `python make_policy_pdfs.py <out_dir>` (reportlab). Each topic is one numbered heading.

## Coverage checklist (BR-61)

Suggested `question_key` values for `hotelflow/rag/coverage_questions.yaml`.

| question_key | Sunrise Inn (`sunrise-inn`) | Lakeview Retreat (`lakeview-retreat`) |
|---|---|---|
| `pets` | covered: 5. Pets | **missing** |
| `parking` | covered: 6. Parking | covered: 5. Parking |
| `smoking` | covered: 7. Smoking | covered: 6. Smoking |
| `breakfast` | covered: 8. Breakfast | covered: 7. Breakfast |
| `id_at_checkin` | covered: 2. ID Required at Check-in | covered: 2. ID Required at Check-in |
| `extra_bed` | covered: 10. Extra Bed | covered: 9. Extra Bed |
| `airport_transfer` | covered: 11. Airport Transfer | **missing** |
| `wifi` | covered: 9. Wi-Fi | covered: 8. Wi-Fi |
| `quiet_hours` | covered: 12. Quiet Hours | **missing** |
| `early_checkin_late_checkout` | covered: 4. Early Check-in and Late Checkout | covered: 4. Early Check-in and Late Checkout |

Expected judge result: Sunrise Inn has 0 missing. Lakeview Retreat has exactly 3 missing:
`pets`, `airport_transfer`, `quiet_hours`.

The Lakeview PDF was checked to contain no words about animals, airports, transfers, shuttles,
noise, quiet or night-time rules, so nothing gives the judge partial evidence.

## Other sections (not on the checklist)

| Topic | Sunrise Inn | Lakeview Retreat |
|---|---|---|
| Check-in and checkout rules | 1. Check-in and Checkout | 1. Check-in and Checkout |
| Cancellation policy | 3. Cancellation Policy | 3. Cancellation Policy |
| Visitors | 13. Visitors | not present |
| Swimming pool | not present | 10. Swimming Pool |
| Lake activities | not present | 11. Lake Activities |
| Spa | not present | 12. Spa |
| Contact | 14. Contact | 13. Contact |

## Sample facts for AC-04 evals

None of these ask for check-in/checkout times or the cancellation cutoff hours. Those come from the
database (BR-02, BR-32), not RAG, so keep them out of RAG eval sets.

| Hotel | Question | Expected answer | Section |
|---|---|---|---|
| sunrise-inn | Can I bring my dog? | No pets; certified service dogs welcome with notice | Pets |
| sunrise-inn | When is breakfast? | 7:00 to 10:30 am, Morning Table, ground floor | Breakfast |
| sunrise-inn | Is PAN card OK as ID? | No; Aadhaar, passport, driving licence or voter ID | ID Required at Check-in |
| sunrise-inn | What are the quiet hours? | 10:00 pm to 7:00 am | Quiet Hours |
| sunrise-inn | Can you pick me up from the airport? | Yes, private car, share flight details 24 h ahead | Airport Transfer |
| lakeview-retreat | Is parking free? | Yes, open-air next to the main lodge, EV charging | Parking |
| lakeview-retreat | Wi-Fi network name? | Lakeview-Guest, password at check-in | Wi-Fi |
| lakeview-retreat | Can I swim in the lake? | No; use the pool (7 am to 7 pm) | Lake Activities |
| lakeview-retreat | Can I bring my cat? | Not covered: agent says so and offers hand-off (until manager FAQ answers it) | none |
| lakeview-retreat | Do you have an airport shuttle? | Not covered: same as above | none |
