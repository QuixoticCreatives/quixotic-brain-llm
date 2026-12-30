# Maqsad QA walkthrough: checklist

Goes with the video `Maqsad-QA-walkthrough.mp4` (English voice and captions, 14.7 min). The tester fills the Excel copy `Maqsad-QA-checklist.xlsx`.
Recorded 30 Dec 2026 on the local QA copy (`scripts/qa_up.py`, `qa_copy` database, test accounts only). No answer model was connected on that PC,
so the answer screens in the video come from older test chats that were answered when one was connected. Part 4's panel uses the extension's
test page (`quixotic-extension/scripts/harness.js`, fake answers). Part 5 (Portal) is slides plus the public sign-in page, because the admin-only
Portal entry is not released yet.

## Before you start

- Use Google Chrome on a computer. Website: https://maqsad.quixoticcreatives.com (Portal: https://portal.quixoticcreatives.com).
- Get an ADMIN username and password from Aizaz. Never share them or type them into anything except these two websites.
- Use clearly fake test data only: a name like "Ayesha QA Test", an email you own, and a knowledge entry whose title starts with "QA test".
- If an answer says "The answer service is unavailable right now", write it down as a problem (the AI model is not connected).
- Part 5 (Portal) works only after the new Portal update is released; if you see no Maqsad item, note "not released" and skip it.

## Steps

| Step | Video | Part | What to do | What must happen | Pass/Fail |
|---|---|---|---|---|---|
| 1.1 | 1:18 | A new seller asks for an account | Open the Maqsad website | The sign-in page opens with the Quixotic AI logo, two boxes and an orange Sign in button. | |
| 1.2 | 1:28 | A new seller asks for an account | New here? Click "Create an account" | Screen opens with no error. | |
| 1.3 | 1:34 | A new seller asks for an account | The account request form opens | Full name, username, work email, password, confirm password, department and phone are shown. | |
| 1.4 | 1:42 | A new seller asks for an account | Fill in your name, username, email and password | Screen opens with no error. | |
| 1.5 | 1:54 | A new seller asks for an account | Choose your department: "Sales - Fresh Seller" | The list shows the company departments. Company Wide must not be pre-selected. | |
| 1.6 | 2:02 | A new seller asks for an account | Click "Request account" | Screen opens with no error. | |
| 1.7 | 2:06 | A new seller asks for an account | "Check your email" â€” open the link we sent you | A confirmation email arrives within a minute. Its link opens Maqsad and says the email is confirmed. | |
| 2.1 | 2:20 | Admin approves the seller and adds knowledge | Click the link in the email: email confirmed | The page says the email is confirmed and that an administrator still has to approve the account. | |
| 2.2 | 2:33 | Admin approves the seller and adds knowledge | Test: sign in before approval must be refused | Sign-in is refused with a "waiting for approval" style message. No chat screen opens. | |
| 2.3 | 2:48 | Admin approves the seller and adds knowledge | Now sign in as the ADMIN | Screen opens with no error. | |
| 2.4 | 2:57 | Admin approves the seller and adds knowledge | The admin sees a "Workspace" menu on the left | Workspace shows Knowledge, Manage and Administration groups. A seller account must NOT see them. | |
| 2.5 | 3:09 | Admin approves the seller and adds knowledge | Click "Access requests", then "Approve" on the new person | The new person shows with name, email, username and requested department. Approve is green; Reject is red. | |
| 2.6 | 3:21 | Admin approves the seller and adds knowledge | Choose role "Employee" and tick their department | Role defaults to Employee. Only the requested department is ticked. Company Wide is never ticked automatically. | |
| 2.7 | 3:36 | Admin approves the seller and adds knowledge | A message says the person can now sign in | Green toast "<name> can now sign in". The row is gone from the list. | |
| 2.8 | 3:44 | Admin approves the seller and adds knowledge | Users: search the name, check it says "Active" | State Active, role Employee, can see Sales - Fresh Seller only. Suspending them must sign them out at once. | |
| 2.9 | 4:00 | Admin approves the seller and adds knowledge | Add information: write a short test entry | Screen opens with no error. | |
| 2.10 | 4:16 | Admin approves the seller and adds knowledge | Click "Send for review" | A message confirms it was sent for review. It must NOT appear in answers yet. | |
| 2.11 | 4:26 | Admin approves the seller and adds knowledge | Click "Approvals" and open the entry | The entry shows as Waiting for review, with who sent it and when. | |
| 2.12 | 4:35 | Admin approves the seller and adds knowledge | Read it, then click "Approve" | Approve, Ask for changes and Reject are shown. After Approve it moves to Published. | |
| 2.13 | 4:47 | Admin approves the seller and adds knowledge | Knowledge: search for the entry, it is "Published" | The entry is Published, version 1, department Sales - Fresh Seller. If it says Under review, the approval did not go through. | |
| 2.14 | 5:01 | Admin approves the seller and adds knowledge | Insights: what is missing from Maqsad | Questions and counts are shown, but no names of who asked. | |
| 2.15 | 5:19 | Admin approves the seller and adds knowledge | Approvals â†’ "Sales examples": approve or reject past chats | If examples wait: each shows the client message, seller reply and Approve / Reject. If none: "All caught up". | |
| 2.16 | 5:38 | Admin approves the seller and adds knowledge | Open "Documents" and check it loads | The list opens with no error. | |
| 2.17 | 5:45 | Admin approves the seller and adds knowledge | Open "Dashboard" and check it loads | Numbers load. No individual chat text is shown. | |
| 2.18 | 5:54 | Admin approves the seller and adds knowledge | Open "Departments" and check it loads | Fresh Seller and Upseller are both listed. | |
| 2.19 | 6:02 | Admin approves the seller and adds knowledge | Open "Vocabulary" and check it loads | The list opens with no error. | |
| 2.20 | 6:10 | Admin approves the seller and adds knowledge | Open "API keys" and check it loads | The page opens. Full keys are never shown again after creation. | |
| 2.21 | 6:19 | Admin approves the seller and adds knowledge | Open "System" and check it loads | Every part shows a state. Note any part shown as down. | |
| 3.1 | 6:26 | The seller uses Maqsad | Sign in as the seller: the chat page opens | Sign-in works after approval. NO Workspace / admin menu is shown to a seller. | |
| 3.2 | 6:41 | The seller uses Maqsad | The question box and its buttons | Screen opens with no error. | |
| 3.3 | 7:06 | The seller uses Maqsad | Click "+" to see the answer modes | The menu lists Answer, Search only, Translate and Choose a client. Picking a mode shows a small orange chip you can cancel. | |
| 3.4 | 7:25 | The seller uses Maqsad | Type a question and press Enter (or the arrow) | Ask the exact test entry: the answer must say 30 minutes at 2:00 AM and 15 minutes at 5:00 AM, and list "QA test - Night shift break times" as a source. | |
| 3.5 | 7:41 | The seller uses Maqsad | A good answer: 3 reply options you can copy | Three options, each with a copy icon. Copy puts the exact text on the clipboard. | |
| 3.6 | 7:56 | The seller uses Maqsad | Check "Why", the confidence and the sources | A confidence label and at least one source. Opening a source shows that document. No price, refund or discount appears without a source. | |
| 3.7 | 8:10 | The seller uses Maqsad | Rate the answer and rewrite it | Thumbs up/down save feedback (Insights shows the count). Each rewrite button gives a new version. | |
| 3.8 | 8:22 | The seller uses Maqsad | No approved answer: Maqsad must say so, never guess | For a question with no approved knowledge, the reply is exactly that sentence, with a Report missing information button. It never invents a policy, price, refund or discount. | |
| 3.9 | 8:49 | The seller uses Maqsad | Your old chats: search them on the left | Search filters the list. A seller never sees anyone else's chats. | |
| 3.10 | 9:00 | The seller uses Maqsad | The "..." next to a chat: Rename or Delete | Rename changes the title. Delete asks to confirm, then removes it from the list. | |
| 3.11 | 9:08 | The seller uses Maqsad | "New chat" starts a fresh conversation | Screen opens with no error. | |
| 3.12 | 9:13 | The seller uses Maqsad | Your account menu (bottom left) | Each item opens. Log out returns to the sign-in page; pressing Back must not show chats again. | |
| 4.1 | 9:31 | The Discord reply helper | Click "Install Discord helper" on the left | Screen opens with no error. | |
| 4.2 | 9:45 | The Discord reply helper | Install 1. Download the helper | The guide shows 7 numbered steps and remembers which step you reached. | |
| 4.3 | 10:04 | The Discord reply helper | Install 2. Unzip it | Screen opens with no error. | |
| 4.4 | 10:29 | The Discord reply helper | Install 3. Open Chrome's extensions page | Screen opens with no error. | |
| 4.5 | 10:50 | The Discord reply helper | Install 4. Turn on Developer mode | Screen opens with no error. | |
| 4.6 | 11:08 | The Discord reply helper | Install 5. Load the helper | Screen opens with no error. | |
| 4.7 | 11:29 | The Discord reply helper | Install 6. Pin it to the toolbar | Screen opens with no error. | |
| 4.8 | 11:46 | The Discord reply helper | Install 7. Use it on Discord | Screen opens with no error. | |
| 4.9 | 12:14 | The Discord reply helper | In Discord, open a client chat and click the Q icon | The panel shows the client's latest message and a Suggest Reply button. | |
| 4.10 | 12:30 | The Discord reply helper | Click "Suggest Reply": the reply ideas appear | Replies appear in under a minute and fit the client's message. Copy puts the text on the clipboard. | |
| 4.11 | 12:49 | The Discord reply helper | The get-to-know reminder under the replies | The reminder shows 1 or 2 questions. Not yet hides it. It must NOT show when the client is upset. | |
| 5.1 | 13:05 | Maqsad inside the Portal (admin only) | Sign in to the Portal as an ADMIN | Portal sign-in works. Only office internet may be allowed. | |

## After testing

- Ask the admin to archive the "QA test" knowledge entry (Knowledge > open it > Archive) and to deactivate the test seller account (Users).
- Send this filled file and your screenshots to Aizaz.
