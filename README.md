# Garage Log

A storage-updates demo for a collector-car storage shop. Owners who store a $300K car want to know it's being looked after; this turns the shop's routine care into a regular text the owner actually sees.

**Try it on your phone:** https://nashmahler.github.io/garage-log/

## What it does

1. **Today:** every stored car with something due, worked out in code from the shop's care rules: battery check every 14 days, start and run every 30, a wash every 30, and a warning 30 days before registration or insurance expires.
2. **Check-in:** a tech taps what they did (battery tended with the voltage, started and ran, tires, wash, moved), snaps a photo, and adds a note.
3. **Owner text:** a preview of the text the owner gets, with the photo. Sending it updates the car's care dates, so it drops off the Today list.
4. **Owner requests:** "Can you have the GT3 ready Friday at 9am?" becomes a task with a deadline and a prep checklist, and a one-tap "it's ready" text when it's done.

## Monthly report and market watch

On the 1st of each month a GitHub Actions job (`python -m garage`) builds each owner's report:

- **Care summary**, counted in code from the check-in log: battery checks with the last voltage, start-ups, washes, photos.
- **Market watch:** [Perplexity](https://docs.perplexity.ai) searches recent public sales of each model (auctions and dealer sales). A sale only reaches an owner if **its link was one of the sources the search actually returned**, it has a real price, and it sold in the last 45 days. Anything else is dropped. If nothing passes, the report says *"No verified public sales of your model in the last 45 days"* instead of guessing.
- **Owner texts → pickup tasks:** [Grok](https://docs.grok.com) reads texts like *"Could you have the Bronco ready Saturday around 10?"* and returns the car, date and time as structured data. Code checks that the car belongs to that owner and the time is real and in the future, and then it shows up as a **proposed** task. Nothing becomes a task until a person taps Confirm. Texts that aren't requests are left alone, and anything unclear goes to a person with the reason.

Limits: one Perplexity call per car model per month and one Grok call per text, cached by input, so a run costs a few cents. A failed call is logged and the run carries on.

```
pip install -r requirements.txt
python -m pytest -q          # every check, with fake API replies
PERPLEXITY_API_KEY=... XAI_API_KEY=... python -m garage
```

## Rules

- Due dates are computed in code from fixed rules, never guessed.
- Sample data only: owners are fictional, car models are real, no plates or contact details.
- Nothing is sent. "Send" shows the text as delivered in the demo.
- Market prices come only from sales whose link the search returned; a Grok reading is only a proposal until a person confirms it.
- The app is one HTML file that reads `data/`, with no backend and no tracking. Taps live in memory, so a refresh resets the demo.

## What a real version would add

- A database (Supabase) for cars, owners and every update, so each car has a full care history.
- Texting from the shop's own number (Twilio), with owners replying in the same thread.
- A monthly care report per owner, and reminders for paint-protection and ceramic-coating upkeep.
