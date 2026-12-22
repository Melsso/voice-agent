# Manual checks

What the automated tests cannot cover: real speech, real speakers and a real network path.
Use headphones unless the step says otherwise. Tick each box with the date and the result.

## Voice, local

- [ ] Press Start, allow the microphone. The blurred overlay lifts when the mic is on, and the timer starts then.
- [ ] Say: "Create a contact Ada Lovelace, email ada at example dot com." The agent speaks, fills the form, reads the values back, and saves.
- [ ] Say: "Open the contact you just created." The record opens.
- [ ] Say: "What did you do?" The answer matches what happened.
- [ ] Create another contact. While it reads the values back, say: "No wait, the last name is Byron." Nothing is saved with the old name, and the new name is read back.
- [ ] Say a correction just after the read-back ends, inside the stop window.
- [ ] Midway through a task, ask: "What are you doing right now?"
- [ ] Say only "Create a contact Ada." The agent asks for the last name.
- [ ] Say "Delete this contact", then "stop" at the confirmation. The record stays.
- [ ] Press Pause midway, then Resume. The agent re-checks the page and continues.

## Echo

- [ ] Repeat one task without headphones, speakers at normal volume. Note whether the agent reacts to its own voice, and whether any save is aborted.
- [ ] If "speech was heard but its words never arrived" appears, save the browser console lines starting with `[listener]` and the backend lines starting with `[stt]` from that moment.

## Takeover and limits

- [ ] Open the page from a second device while a session runs. It offers to take over, and the first device is told it was replaced.
- [ ] After the takeover the second device shows the same conversation and screen. If the agent was mid-task it is paused.
- [ ] Let a session reach the time limit. It ends with a clear message.

## Public link

- [ ] Open the tunnel address from a phone on mobile data and run a short task.
- [ ] Check the server log shows the visitor's real address in any `guard:` line, not 127.0.0.1.
- [ ] Note which phone browsers work.
