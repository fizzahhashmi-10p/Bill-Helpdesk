# Coding agent prompts

The prompts used to develop this solution with Claude Code, in chronological order. Messages about the author's own account and billing are omitted.

The solution's own AI prompts are in `source/helpdesk/prompts/`. Its requests to the Gemini API and the responses are in `llm_calls.jsonl`, without images or keys.

## Session 1

**2026-12-26 13:48 UTC**

> Analyze the requirements in this document and design a step-by-step implementation plan for a new project. Specify which tools and dependencies need to be installed—including recommended LLM, frontend, and backend technologies.

**2026-12-26 17:34 UTC**

> Approved. Please proceed with the implementation plan.

## Session 2

**2026-12-26 18:51 UTC**

> Explain each component of the current project, including the purpose of every tool used. Clarify which components handle the UI, backend, model inference, and OCR, and explain where and why the Anthropic API key is required.

**2026-12-26 19:13 UTC**

> Review the attached challenge rules and adjust the application so it runs completely without incurring any additional costs.

**2026-12-26 19:33 UTC**

> Allow sufficient execution time; the full run is estimated to take at least 30 minutes.

**2026-12-26 19:37 UTC**

> Pausing for today; we will resume tomorrow.

**2026-12-27 09:36 UTC**

> Calling the external API is significantly too slow—processing a single image takes over 5 minutes without returning a response even after multiple retries. Investigate whether switching to a locally downloaded model is feasible, and recommend a faster, more efficient alternative.

**2026-12-27 10:18 UTC**

> Did the execution complete?

**2026-12-27 10:21 UTC**

> Review the entire codebase for optimization opportunities, remove unnecessary comments, and prepare it for submission. Remove the deployment feature and keep the application as compact as possible.

**2026-12-27 10:59 UTC**

> Pausing for today; we will resume tomorrow.

**2026-12-28 08:45 UTC**

> Review the generated output and verify whether it is correct.

**2026-12-28 08:58 UTC**

> Run `generate.py` and verify the newly generated files.

**2026-12-28 09:33 UTC**

> If Urdu responses are not part of the requirements, remove that feature.

**2026-12-28 09:37 UTC**

> Compare the current implementation against the requirements document and identify any missing requirements.

**2026-12-28 09:40 UTC**

> Identify any implemented features that are outside the original requirements, and retain them only if they work reliably. Ensure all documentation and instruction files align with both the original requirements and the final implementation.

**2026-12-29 02:59 UTC**

> Keep the existing generated files as they are without regenerating them. Run the analysis and verify the accuracy of the results.

**2026-12-29 03:03 UTC**

> Prepare a zip archive for submission, excluding all user credentials and API key–related data or files. Save the archive to the Desktop with an appropriate name for the first iteration of this project.

## Session 3

**2026-12-29 03:35 UTC**

> Enhance the application with a personalized helpdesk experience: ask users for their email address and communicate with them in a friendly tone. Add ticket creation for bills that need review: raise a ticket to a dummy authority account with a title and description, attach the bill, and state what was found to be wrong.

**2026-12-29 03:57 UTC**

> Improve the ticketing system so that tickets are maintained over time: give users a view of their ticket history and let them switch between tickets.

**2026-12-29 04:01 UTC**

> Redesign the user interface to be more colorful, interactive and inviting, and move the switch between tickets and bills to a clearly visible position.

**2026-12-29 04:10 UTC**

> If a ticket already exists for a bill, do not offer the option to create another one, to avoid duplicates.

**2026-12-29 14:58 UTC**

> Add a pie chart of charges and taxes combined and a line chart of past bills. Keep the current theme, follow good interactive UI practice, and place the charts under the bill image, to the left of the tabular data.

**2026-12-29 15:03 UTC**

> Place each chart directly beside its tabular data: the pie chart next to the charges and taxes, and the line chart next to the past bill data.

**2026-12-29 15:10 UTC**

> Make the layout of each chart and its table responsive, giving the chart 60% of the width and the table 40%.

**2026-12-29 15:12 UTC**

> Make the pie in the pie chart larger.

**2026-12-30 12:15 UTC**

> Make the sign-in page more symmetrical, with all content spanning a consistent width. Add a background so the page does not look empty, and consider placing the email sign-in box on a card.

## Session 4

**2026-12-30 14:09 UTC**

> Review the code and implement any worthwhile improvements. Once none remain, commit the code and create the final zip archive for submission.
