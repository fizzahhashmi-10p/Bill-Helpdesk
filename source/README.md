# Bill Helpdesk Assistant

Reads K-Electric, LESCO and IESCO electricity bills from images, checks that the printed numbers agree, answers customers' questions and drafts replies.

## Setup

Needs **Python 3.14** and a free Gemini API key. Run everything from the `source` folder.

Windows (PowerShell):

```powershell
py -3.14 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

macOS or Linux:

```bash
python3.14 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Then get a free key at https://aistudio.google.com/apikey, open `.env` and set `GEMINI_API_KEY`. No payment card is needed. Use a Google project **without billing** turned on: in a project with billing, the same requests are charged.

## Start the app

```
streamlit run app.py
```

It opens at http://localhost:8501 and first asks for your email, which keeps your bills and tickets together. Add one or more bill images and select **Read bills**. Each bill becomes a case with:

- **Charts:** beside their tables, a donut of charges and taxes, and a line of past bill amounts or units
- **Details:** the Level 1 fields, plus past months if the bill prints them
- **Bill check:** the four checks with the numbers compared, and a status of Ready or Needs review
- **Questions:** answers to customers' questions, each with a draft reply to edit and copy

The case list can be filtered by status and provider.

## Review tickets

A bill marked Needs review offers a ticket for the billing authority, with a title, a description of what didn't add up and the bill attached. You can edit the text before creating it. Each bill gets one ticket. Once it exists, the app links to it instead of offering another, also when the same bill is uploaded again as a different photo. That match uses the provider, month, meter reading and amount, so it can miss if one of them is read differently.

**My tickets**, in the switch at the top of the page, keeps the history, including tickets for bills you later remove. Filter by Open or Resolved, switch between tickets, and see when each was created, emailed, resolved or reopened. Resolving is something you mark yourself; the app doesn't read replies from the authority.

By default the ticket is saved in the app and can be downloaded as an `.eml` file. To email it, set `TICKET_TO` to a dummy inbox you control and fill in the `SMTP_` settings in `.env`. For Gmail, use `smtp.gmail.com`, port 465 and an [app password](https://myaccount.google.com/apppasswords).

## Generate both CSV files

```
python generate.py --bills ../data/test/bills --templates ../data/test/csv --output ../output
```

The challenge's bills and templates are not included here. Put them in a `data` folder next to `source`, as in the command above, or use your own paths. `--bills` is the folder of images. `--templates` is the folder with the supplied `level1.csv` and `level2.csv`. The files are written only when every row has a result. Results are saved as they arrive, so running the command again after a failure repeats only what is missing. Add `--fresh` to ignore saved results.

On the free tier, expect the 10 test bills and 120 answers to take about half an hour or more, because the command waits whenever a per-minute limit is reached.

## Tests and accuracy

```
python -m pytest
```

The tests use a fake API, so they need no key.

To measure accuracy (optional), type the correct Level 1 values of some bills into a folder, one `<bill_id>.json` per bill in the Level 1 format. No such files are included. Then run:

```
python evaluate.py --bills <folder of images> --labels <folder of json files>
```

## How it works

| File | Job |
|---|---|
| `app.py` | Helpdesk screen |
| `generate.py` | Creates the CSV files |
| `evaluate.py` | Optional accuracy check |
| `helpdesk/service.py` | Reads bills, answers questions, drafts replies. Used by both of the above |
| `helpdesk/llm.py` | All Gemini API calls, waiting out limits and switching models |
| `helpdesk/images.py` | Image loading, rotation and close-ups |
| `helpdesk/export.py` | Fills in the CSV templates |
| `helpdesk/store.py` | Saves cases and results in SQLite |
| `helpdesk/checks.py` | Bill checks and case status |
| `helpdesk/charts.py` | Chart data and descriptions |
| `helpdesk/tickets.py` | Review ticket wording and email |
| `helpdesk/calculator.py`, `grounding.py` | Exact maths, and tracing figures back to the bill |
| `helpdesk/prompts/` | Every prompt |

1. **Read:** the model reads the Level 1 fields three times at once, and code keeps the value most readings agree on. A separate request reads other details such as usage history. The model gets the whole bill and three overlapping close-ups, because Gemini gives every image the same number of tokens whatever its size.
2. **Check:** plain Python runs the four checks. They never change a value.
3. **Answer:** the model picks the figures and a calculator tool does the maths. Code then looks for each figure on the bill or in a calculation. Any it can't find go back to the model once, as does an answer containing Urdu. Figures that remain untraced are flagged to staff.

## Design decisions

- The model does the reading and wording. Python does the arithmetic, checks and status.
- Usage history and similar details are kept apart from the Level 1 JSON, so `level1.csv` has only the required fields.
- The app runs on Gemini's free tier with Flash-Lite models. On a training bill, one Flash-Lite reading got every Level 1 field right in about 6 seconds, while the larger Flash models were overloaded or took minutes. Flash-Lite also has a larger free daily quota.
- When a model is slow, overloaded or out of daily quota, the next one in `READ_MODELS` or `ANSWER_MODELS` takes over. The log records which model gave each response.
- Single readings of the same image sometimes differ by a digit, so each bill is read three times and code takes the majority for each field.
- Results are saved by image, model list, settings and prompt, so the app and the CSV files show the same results.

## Known limitations

- A photo that is sideways without a rotation tag is sent as it is.
- Figure tracing ignores whole numbers up to 31, 100 and years, so staff should still check small counts.
- If a bill has several meter readings, such as peak and off-peak, the units check uses only the main pair.
- Free quotas are set by Google per project and can change. See yours at https://aistudio.google.com/rate-limit. They reset at midnight Pacific time.
- Three readings can still agree on the same wrong digit on a smudged photo.
- If the backup model takes over, results may be less accurate.

## Data and privacy

Bill images are sent to the Gemini API. On the free tier, Google may use them to improve its products, so real customers' bills should use a paid project. Cases, tickets and the email you enter are stored in `helpdesk.db` on your computer. The email is not sent to the Gemini API; a ticket you send includes it and the bill image. The email is not verified, so it separates people's lists but is not a password. The prompts exclude personal identifiers, and code hides ID-like numbers in answers. Prompts and responses are logged to `../trajectory/llm_calls.jsonl` without images or keys.

## AI usage

- **Models in the solution:** Gemini 3.5 Flash-Lite (`gemini-3.5-flash-lite`) and Gemini 3.1 Flash-Lite (`gemini-3.1-flash-lite`)
- **APIs and services:** Google Gemini API (free tier)
- **OCR libraries:** none
- **AI tools used to write the code:** Claude Code (Claude Opus 5.6 and Claude Sonnet 5.6)
- **Prompts and history:** coding prompts are in `../trajectory/coding_prompts.md`, and the solution's AI calls are in `../trajectory/llm_calls.jsonl`
