# Garage Log

A storage-updates demo for a collector-car storage shop. Owners who store a $300K car want to know it's being looked after; this turns the shop's routine care into a regular text the owner actually sees.

**Try it on your phone:** https://nashmahler.github.io/garage-log/

## What it does

1. **Today:** every stored car with something due, worked out in code from the shop's care rules: battery check every 14 days, start and run every 30, a wash every 30, and a warning 30 days before registration or insurance expires.
2. **Check-in:** a tech taps what they did (battery tended with the voltage, started and ran, tires, wash, moved), snaps a photo, and adds a note.
3. **Owner text:** a preview of the text the owner gets, with the photo. Sending it updates the car's care dates, so it drops off the Today list.
4. **Owner requests:** "Can you have the GT3 ready Friday at 9am?" becomes a task with a deadline and a prep checklist, and a one-tap "it's ready" text when it's done.

## Rules

- Due dates are computed in code from fixed rules, never guessed.
- Sample data only: owners are fictional, car models are real, no plates or contact details.
- Nothing is sent. "Send" shows the text as delivered in the demo.
- One HTML file, no backend and no tracking. State lives in memory, so a refresh resets the demo.

## What a real version would add

- A database (Supabase) for cars, owners and every update, so each car has a full care history.
- Texting from the shop's own number (Twilio), with owners replying in the same thread.
- Owner replies read into tasks automatically ("ready Friday at 9" becomes a deadline), with a person confirming.
- A monthly care report per owner, and reminders for paint-protection and ceramic-coating upkeep.
