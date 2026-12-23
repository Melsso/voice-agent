# Limitations

What does not work, what is unverified, and what to expect. Where something was observed
during testing, it says so. Where it is an assumption, it says that too.

## Speech

- **Short corrections can be misheard.** Speech recognition is Whisper `small.en`, run once per
  spoken clip. In testing, "Actually make it Eva" was heard as "Actually, my kid", and "create it"
  as "Created." A misheard correction can arrive too late or in the wrong form, and a misheard
  "yes" cancels a save.
- **Echo is possible without headphones.** The agent's voice can reach the microphone and be treated as the user. In one early test a save was aborted with "speech was heard but its words never arrived": the browser reported speech, but no words came back within 15 seconds. The cause was not established. In a later full manual session on laptop speakers, with saves, corrections and a delete, no echo problem was seen. Headphones are still recommended.
- **English only.** Recognition, the voice and the prompts are English.
- **No push-to-talk.** The microphone is always listening while a session runs.
- **Tested on a few setups.** Desktop Chrome on macOS, and Brave on iOS over Wi-Fi, both through the public link. Other browsers are untested.

## Saving and deleting

- **A click in flight cannot be undone.** The agent waits a short window (1 second by
  default) after reading the values back. Speech that starts after the window cannot stop the
  save. If a correction arrives after a save, the agent says what was saved and offers to edit
  the record.
- **Only silence or a plain yes proceeds.** Any other speech in the window cancels the save, so a
  misheard or unrelated sound can cancel one. The agent then asks what to change.
- **The window is the only guard for the final click of a delete,** not for the steps before it
  (opening the record, opening the actions menu). Those steps change nothing.
- **"Saved" means the page confirmed it,** because the address changed to the record's page.
  That is the app's own evidence. It is not an independent check of what is stored, and the
  field values are what the agent typed.

## Scope

- **Contacts only.** Create, find, open, edit and delete. Accounts, leads, opportunities, tasks,
  importing, exporting, email and administration are refused.
- **Deleting is one record at a time,** from the record's page. The agent can delete any
  contact in the shared demo, including contacts made by other visitors.
- **The map of other screens is a snapshot.** It was crawled on 2026-12-21 from the public demo.
  Five lists could not be read, so the agent has no columns for them: Email,
  KnowledgeBaseArticle, Product, ReturnOrder and CreditNote. The agent is told to say it does not
  know.
- **The page is read as text,** as a list of controls with numbers, not as an image. Pages with
  unusual widgets, frames or canvases would need new code. The page-reading script and the
  selectors are written for EspoCRM.

## The shared demo

- **It is a public demo shared with other people.** Lists contain records the agent did not
  create, names collide, and data can change or disappear without notice. Duplicate warnings
  can appear for names the agent has never seen.
- **Test records stay behind.** Contacts the agent creates remain in the demo unless someone
  deletes them.

## Availability and limits

- **The public link runs on the author's laptop** through a Cloudflare quick tunnel. The
  address changes at every start, and the demo is reachable only while the laptop is on and the
  script is running.
- **One visitor at a time.** A new visitor can take over the running session, which
  disconnects the previous one. A session lasts 10 minutes.
- **The model budget is small and held in memory.** 400 calls in total, 200 per day, 100 per
  visitor per day, 80 per visitor per hour. Restarting the server resets the counters. The real
  backstop is the spending limit set in the Anthropic console. When the budget is used up, a
  scripted stand-in answers. It can create a contact and say what it did, and nothing else.
- **If the limit is reached in the middle of a task,** the stand-in does not continue the task.
  It says it stopped and asks the user to check the screen.
- **Visitors are told apart by network address.** Behind the Cloudflare tunnel the server uses the client address that the tunnel forwards. In a test with a laptop and a phone, the log showed a different real address for each. Visitors behind the same router can share one address, and then share the per-visitor limits.
- **The per-address limiter is coarse.** It blocks floods of page loads and connections for five
  minutes, longer for repeat offenders. It is in memory, and rotating addresses defeats it.

## Agent behavior

- **It is a language model.** Behavior varies between runs. The benchmark ran each scenario
  three times on one model, so its percentages are weak evidence.
- **Rules in the prompt are not guarantees.** For example, an early version put a single given
  name into the Last Name box to satisfy the required field. A prompt rule fixed it in testing.
  Nothing in the code stops the same mistake from returning.
- **Page text is treated as data,** and the agent can only reach allowed routes and hosts and
  cannot press destructive buttons such as export or mass update. This was not tested against a
  deliberately hostile record in the shared demo.
- **Time to a saved contact is about 17 seconds in the benchmark,** most of it speech. The agent
  says a sentence before every action, reads the values back, and waits for the stop window.
- **In about a third of the runs the model speaks before it acts, on top of the action's own sentence.** In 8 of the 24 
  benchmark runs the model wrote text before a tool call (a count from the saved traces), and that 
  text is spoken as well. In one trace it was a third-person planning sentence: 
  "The user gave first name Ada and last name ..., so I can fill both". The extra sentence slows 
  the action, because speech is queued one sentence at a time.
- **Record ids are hidden** from speech and from the conversation panel. The model still sees
  them, and the text it writes is filtered when it is spoken or displayed, not before.

## Testing

- **The benchmark types its input,** so speech recognition and echo are not covered. Those are
  checked by hand, with a checklist.
- **The benchmark's wording checks are heuristics.** Two of them produced false alarms in the
  recorded run. They are described in TECHNICAL.md.
- **Result numbers include simulated speech playback,** based on the length of the generated
  audio.
