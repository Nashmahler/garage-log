# Garage Log (public repo)

Public portfolio project: never mention job searching, applications, or resumes, and never commit secrets.

## Rules
- Owners and all sample data are fictional. Never use a real shop's name, logo or customer data.
- Due dates are computed in code from the rules in index.html, never by a model.
- Nothing is sent to anyone; "Send" is a demo.
- Market watch: a sale reaches a report only if Grok's quote appears word for word in a Perplexity search result, the price is in that quote, and the date is in the window; the link comes from the search result, never the model (garage/core.py verify_sales). Never loosen this to fill a report.
- Grok readings are proposals; code checks car ownership and a real future time, and a person confirms in the app.
- At most one search and one Grok read per model per month, and one Grok call per owner text, cached by input.
- Exception to the commit rules below: the "Monthly report" workflow commits data/generated and data/cache as github-actions[bot].

## Git commits
- Always commit as the author Nash Mahler <mahler.nash@gmail.com>.
- Never set the commit author to Claude or noreply@anthropic.com, and don't add Claude attribution lines.
