# Changelog

## 21 December 2026

- Fix workout autosave and finishing when an exercise has a long muscle label. This fix is local.

## 20 December 2026

- Show saved Coach workouts without a folder under Standalone workouts so they can be started from Log workout. This fix is local.
- Log calisthenics with automatic body weight, added weight, assistance and timed holds. Track rep and hold records. This change is local.
- Choose a type for each working set in the workout day builder. This change is local.
- Use Edit exercise to remove sets in place with row-level × buttons. This change is local.
- Set a weight increment per exercise so workout suggestions match the available equipment. The setting is saved on this device.
- Open the current exercise in Stats from Last time and return to the same spot while the workout and rest timer keep running. 

## 9 December 2026

- Align the Stats icon beside its label in the mobile More menu. This fix is local.
- Hold a planned workout in the mobile calendar for a moment before dragging it to prevent accidental moves. This fix is local.
- Add **Stats** (sidebar between History and Health; More menu on phones): per-exercise progress from completed workouts. Pick an exercise (most recent first, searchable; a bottom-sheet picker on phones) and a 1M / 3M / 6M / 1Y / All period (All by default) to see the best estimated 1RM with its change over the period, the best set, sessions, a 1RM / Volume chart with one point per session, a recent-sessions table, and the muscles worked. Phones switch between Muscles and Recent sessions below the chart. This change is local and has not been deployed.
- Stats rules: warm-ups and unchecked sets are left out, as in History → Analysis. Estimated 1RM uses Epley, like exercise progress. The best set has the highest estimated 1RM, then the heavier weight. Volume is weight × reps. Exercises only logged at 0 kg show reps instead, and 1RM is marked unavailable rather than zero. Loads are in kg, as everywhere in Jern.
- Add `GET /api/v1/dashboard/exercise-body-map` and its read-only demo route. It names an exercise's primary and secondary muscles (bench press: Chest; Front delts, Triceps) and returns the heat map's artwork for them. Shoulders and broad groups are narrowed by the exercise name, as on the dashboard.
- The muscle map reuses the dashboard's figures with solid primary and muted secondary highlights in the theme accent, stronger contrast in dark mode, and a legend whose muscles can be tapped to spotlight them. A muscle without artwork, such as rear delts, is listed as not drawn.
- Curls that wger lists under the brachialis alone, such as preacher and concentration curls, now also highlight the biceps in the same role. The brachialis lies under the biceps and its artwork is a thin strip, so those curls showed only a sliver. Stored muscle data is unchanged.
- Draw the hamstrings with Jern's own artwork (`public/muscles/hamstrings.svg`), traced on the body figure, because wger's shows only a thin strip. The dashboard heat map uses it too.
- History → Analysis and Stats now share one helper for grouping logged exercises. The chart step helper moved to `shared/lib`.

- Use the frozen date for dashboard heatmap test expectations so the test passes regardless of the current week.

## 4 December 2026

- Split the 2,500-line `backend/app/main.py` into smaller modules so the backend is easier to navigate: routes in `app/api/`, shared rules in `app/domain/`, plus `models.py`, `schemas.py`, `serializers.py`, `auth.py`, `config.py`, `database.py` and `dev_schema.py`. The API, database schema and migrations are unchanged; the OpenAPI schema and route order are identical before and after. Repeated code for weekly plans, calendar dates, origin checks, muscle labels, Coach streaming and dashboard weeks now lives in one helper each. This change is local and has not been deployed.
- Exercise search no longer holds up other requests while it reads the database. Startup uses FastAPI's lifespan handler instead of the deprecated startup event.

- Fix workout exercise search results sometimes hiding under the iOS keyboard in Add exercise and Substitute. iOS can update the visible screen area after its keyboard event without firing another, so the search sheet kept the old size. The app now rechecks every frame while typing and for a second after, which also fixes other phone dialogs sized to the keyboard. A Playwright test covers it. This fix is local.
- Fix adding exercises in History → Analysis on phones. The comparison chips wrap so the search field and results stay accessible. This fix is local.
- Substitute search now ranks exercises related to the one being replaced first: same primary muscle, then same muscle group, then the rest. Replacing Bench press and typing "fly" lists chest flys before rear-delt flys. An exact name match still comes first, and the replaced exercise is left out. `GET /api/v1/exercises` takes an optional `related_to` exercise ID for this. 

## 29 November 2026

- Add Settings → Themes → **Interface size**. **Auto**, the default, keeps the current behavior and enlarges Jern to fill windows larger than 1440 × 810, about 178% on a 2560 × 1440 monitor. 90% to 175% sets a fixed size instead. The choice is saved for each screen on the device, so a laptop and an external monitor can use different sizes. Phone layouts are not affected, and a fixed size shrinks in narrow desktop windows so the desktop layout still fits. This change is local.
- Restyle Routines to match the Log workout chooser: same header and type scale, text-link actions, flat folder sections, and **Day N** rows with striping and **Start →**. The folder chevron is now one icon that rotates when opened, instead of two text characters that looked different. This change is local.
- Make the workout day builder readable: its inputs inherited the labels' 10px font and now use 16px, and the labels, column headers, exercise rows, tip, and save button are larger. An empty day says "No exercises yet" instead of showing only column headers. Option menu items are slightly larger. This change is local.
- Stop blurring the page behind small dropdown menus (Routines, Calendar, History, the workout session, and the dashboard week picker). Dialogs and sheets still blur. This change is local.
- Schedule a saved workout for the selected date using Calendar → Add workout. This change is local.
- Blur the page slightly behind every popup instead of leaving it sharp: dialogs, sheets, the coach drawer, the More menu, the mobile weekly plan (which gains a backdrop), the mobile history session, and the option menus on Routines, Calendar, History, the workout session and the dashboard week picker. The page is still not dimmed. Native selects and the bodyweight chart's point editor are unchanged. This change is local.
- Give every scroll area without its own scrollbar the app's thin accent scrollbar, including the page scrollbar, which follows the theme. Hidden scrollbars stay hidden. This change is local.
- Fix autosave and finish conflicts when SQLite reuses a canceled workout ID. Reopening an affected draft keeps its logged sets and repairs its save revision. This fix is local.
- Show compact up and down arrows below Last time in active workouts. Recent working weights, reps, and RPE guide each suggestion. Tap the recommended weight to update eligible sets. The feature is local.
- Reorder exercises by drag and drop instead of the up and down arrows, in the workout day builder and the workout's Exercise overview. Drag the grip handle before an exercise by touch or mouse. Rows slide aside to show where it will land, and the list scrolls when you drag near its edge. Keyboard users can focus the handle and press the arrow keys. Unit tests and a Playwright test for phones cover reordering. 
- Celebrate personal records in the Workout review. A **New personal records** list shows each record with its old value: an exercise's heaviest weight, its total volume across checked working sets, and the workout's total volume compared with earlier sessions of the same workout day. A new workout volume record turns the Volume lifted tile gold with a PR chip and a single shine. Ties and first sessions are not records, and edited past workouts show no records. Animation is off with reduced motion.
- Add `GET /api/v1/workouts/{id}/volume-record`. It returns the best total volume among other completed sessions of the same routine, or of empty workouts with the same name. It is covered by the cross-account security test.


## 28 November 2026

- Add set types: AMRAP, to failure, and drop sets. In the workout day builder, a **Last set** picker sits beside each exercise's move arrows and sets how the last set is done; it stays on the last set when the set count changes. In a workout, tap a set's number to pick its type. History and the calendar label typed sets, and share links keep them.
- A drop set follows the set before it without rest, so the rest timer waits for the end of the drop. Drop sets keep their own weight when the first set's weight is copied, and a new set copies the main set rather than the drop.
- The coach sees set types in routines, workouts, and exercise progress, and its training summary counts AMRAP, failure, and drop sets. It can propose set types for each set; the builder shows those as Custom. Its prompt explains each type and advises using failure and drop sets sparingly.
- Suggest adding weight during a workout when every set at last session's top weight reached the top of the rep range. **Use X kg** moves today's unchecked sets to the new weight. After RPE 9 or a set to failure, the suggestion is marked optional. Drop sets are ignored, and an AMRAP set 2 or more reps past the range also triggers it. It can be turned off in Settings → Workout.
- Migration `0014_set_types` adds `workout_sets.set_type`, `routine_exercises.set_types`, and the rep range on `workout_exercises`, so suggestions still work after a workout is resumed. Back up the database before deploying.



- Add Settings → Workout, saved on each device. **Fill in set weights** has three options. Off keeps the routine's targets. First set copies the first set's weight to later sets you haven't changed or checked. Last session, the default, fills empty sets with last session's weights. Prefilled sets that you haven't changed don't count as logged when you revert a substitute.
- **Add set** copies the weight and reps of the set above it instead of starting at 0 kg × 0.
- Checking a working set starts the exercise's rest timer. In a superset, rest starts when both exercises have finished the round. When rest ends, the phone beeps and vibrates while Jern is open (iPhones don't vibrate, and silent mode mutes the beep). Both can be turned off. The countdown no longer starts one second too high.
- Rename the AI preferences settings tab to Coach so all five tabs fit on narrow phones.
- Open the keyboard when the dashboard's Current weight tile opens the Bodyweight Add form on phones. The input was focused while the form was still hidden, so the focus was ignored.

These changes are local and have not been deployed.

- Bring newly added exercises into view in the active workout header on mobile and desktop. Keep the selection when the server confirms the workout start, and show it as selected in the exercise overview.
- Extend the bodyweight line to the start of the selected range when an earlier weigh-in is available. Use that weigh-in to interpolate the line, while keeping only actual in-range entries selectable.
- Group dashboard components, styles, and tests into bodyweight, health, muscles, overview, and week folders, and document the new layout.

The workout and bodyweight fixes are local.

## 25 November 2026

- Make the Sets by muscle radar chart easier to read: larger spoke labels (12.5px on wide cards), larger legend text and dots, a thicker outline for the current period, and a smaller gap above the chart on desktop. The legend stays in the top-left corner when it fits, so the chart keeps the full card height. This is local and has not been deployed.
- On phones, tapping the Current weight tile on the dashboard's Overview page now slides to the Progress page and opens the Bodyweight Add form with its input focused, so a new weigh-in takes one tap instead of a swipe and a second tap. Desktop and the read-only demo are unchanged. This is local and has not been deployed.
- Show which exercises still have unchecked sets in the Workout review, so missed check marks are caught before finishing. Each listed exercise names how many working sets are unchecked; tapping it closes the review, opens that exercise, scrolls to its first unchecked set, focuses the checkbox and briefly highlights the row. Warm-up sets and exercises with no sets are not listed. This is local and has not been deployed.
- Keep overlapping workout starts from mixing session IDs. Preserve account-scoped unsynced drafts through sign-out, retry draft verification and autosaves after reconnecting, and keep rest timers running while a workout is paused.
- Remove schedule references when a routine or folder is deleted and reject deletion of exercises still used in templates or planned workouts. Show every completed session on its calendar date and use the browser’s local date for training periods and new logs.
- Exclude unchecked sets from training totals, records, and the heatmap. Migration `0013_set_completion` distinguishes new checkbox-aware workouts from older logs without checkbox data.
- Keep short desktop dashboards scrollable and give dialogs Escape, focus trapping, and focus restoration. Improve phone workout-builder labels, touch targets, keyboard scrolling, and bodyweight chart selection.
- Retry dashboard and Google sign-in failures in place, show current bodyweight data after refresh, and retain rejected Coach messages in the composer. Keep the composer focused across the first send and allow a failed Stop request to be retried.
- Check both the web app and API in Docker readiness checks. These changes are local and have not been deployed to production.

## 24 November 2026

- Keep all four Settings tabs within the page on narrow phones so Themes stays visible and tappable.
- Add a Health snapshot to the dashboard in place of "Workouts in selected week". It shows the last seven synced days from Google Health: average steps against the step goal and days at goal, average sleep with a bar per night, average active minutes with a bar per day and the total, and average HRV with a daily line and average resting heart rate. Days without a reading are left out of averages instead of counted as zero, and metrics without permission show "No access". On phones it fills the empty space on the Activity page, with each metric as a row so no caption is cut off. Without a Google Health connection it links to the Health page.
- The snapshot loads the saved health data and, when that is over five minutes old or from another day, syncs in the background, the same rule as the Health page. A background sync does not show the Saving indicator, and a failed sync keeps the saved data on screen. `api()` takes `{ trackWrite: false }` for this.
- Add a Week / Last 7 days switch to the dashboard's week selector. Week shows the selected calendar week with its comparison. Last 7 days shows today and the six days before it, and hides week browsing and comparison, which apply to calendar weeks only. Until you choose, the dashboard behaves as before: the current week, or the last seven days while it has no completed workouts. The selector button now names the period on screen, for example "Last 7 days, Nov 18 – 24", instead of "This week". The choice lasts until the app reloads.
- The muscle heatmap now follows that choice. `GET /dashboard/body-map` and the demo route accept `period=auto|week|last_seven_days` (default `auto`, the previous behaviour), which applies to the current week only.
- Show the Health snapshot in the public demo too, with made-up sample readings labelled "Sample data". The demo publishes the owner's training, but health readings such as sleep, heart rate variability and resting heart rate are more sensitive, so the demo never requests or shows them. The sample is built in the browser, with no new public route and no read of the owner's Google Health connection, and a demo test fails if any demo request mentions health. The demo dashboard's workout list is gone, as in the signed-in app.
- Line up the bottom of the dashboard's lower row on desktop. The Health snapshot and Upcoming now fill the height the This week list sets, so Recovery and the last upcoming session end level with the last week row, with matching tops. In the snapshot, the three tiles get two thirds of the extra height and Recovery one third, and the bars grow to use it. Upcoming only stretches its cards when all four are listed, so one or two planned sessions keep their normal size. Phones are unchanged.
- Fix the SQLAlchemy warning printed when the backend first queries the database ("relationship 'CalendarDayLabel.label' will copy column calendar_labels.id … conflicts with 'CalendarLabel.dates'"). The two relationships share the `label_id` column but were declared separately, so SQLAlchemy treated them as two writers that could disagree, and they did not update each other in memory. They are now linked with `back_populates`. The database and current behaviour are unchanged, and no migration is needed.
- None of these changes have been deployed yet.
- Keep the muscle card the same height in every view on phones. On narrow screens "Volume by muscle group" wrapped to two lines, which made the card taller and squeezed the bodyweight chart only in that view. On phones it now reads "Volume by muscle" on one line. When there is no comparison, as in the last-7-days view, the volume rows drop their empty change column so the bars use the full width, on phones and desktop.
- Make switching to the muscle heatmap smooth. The map starts loading when the Heatmap control is hovered, focused or touched, and waits until the body outlines and every muscle overlay have loaded before appearing in one short fade, instead of the images popping in one at a time. The last map is reused for 30 seconds, so switching back is instant. Changing week keeps the previous map dimmed until the new one is ready, and the loading message only shows if loading takes longer than 0.4 seconds.
- On phones, replace the Volume / Sets / Heatmap buttons in the muscle card with three slim bars beside the title, like the exercise bars in a workout. The card title names the active view, each bar keeps its label for screen readers and a 44px tap target, and the muscle chart gets the freed height, so the radar chart and body map are larger. The bars sit level with the title with no box behind them, including in palette themes such as Nuclear, which gave the old toggle a filled background.
- Add Settings → Dashboard → Sets by muscle chart to choose between the new radar chart (the default) and the previous bar list. The choice is saved on each device, like the color theme, so it needs no server change. The README settings summary now lists it.
- Restore the release size of the muscle heatmap when it shows the last seven days. The "Last 7 days" label now sits under the card title, where other muscle views show it, instead of above the body figures, where it made them smaller.
- Show Sets by muscle as a radar chart. The selected period is a filled outline and the comparison period is a dashed outline, so you can see at a glance which muscles got more or less work. Muscles keep a fixed position around the chart (push, pull, legs, then core), so the shape can be compared week to week. Hover, tap, or use the arrow keys to see a muscle's sets, comparison sets, and change above the chart. The legend shows total sets for each period, and sits in the chart's empty top-left corner when there is room, so the chart can use the full height. The chart is sized from where each muscle name actually sits, so names on diagonal spokes no longer shrink it. Screen readers get a table with every value. Periods with fewer than three trained muscles still use the list. This has not been deployed yet.
- Show the last seven days in Volume by muscle group and Sets by muscle when the current week has no completed workouts.
- Show muscle activity for the last seven days when the current week has no completed workouts, and label the heatmap with that date range.
- Show volume and sessions for the last seven days when the current week has no completed workouts. Last workout now shows how many calendar days have passed since the latest completed session, regardless of the week selected.
- Fix the Nuclear theme looking washed out in the deployed app, with blank swatches in Settings → Themes. Browsers kept an old copy of `/theme-palettes.css` from before Nuclear existed, because public files keep the same URL across releases and nginx sent no caching headers. Builds now add a content hash to `/theme-palettes.css` and `/theme-init.js` in `index.html`, so each release loads its own copy. nginx now tells browsers to revalidate HTML and public files on each load, and to cache the hashed files under `/assets/` for a year. API caching headers are unchanged. A new test fails if a theme in `theme.ts` has no palette block. These changes have not been deployed yet.
- Keep new sign-ins for seven days so Jern can reopen on mobile without another Google sign-in. Signing out still ends the session immediately.
- Add a weight goal under Settings → Goals: No goal, Lose, Maintain, or Gain, with an optional target weight. The goal decides which way the dashboard's monthly weight change is coloured as progress. Maintain counts a change of up to 1 kg a month as progress. With no goal, the change is no longer coloured, where before any gain showed green and any loss red. A target weight can be set with or without a goal. It appears under the Bodyweight title with how much is left, and as a dashed line on the chart when it is close to the logged weights. Without a goal, moving toward the target counts as progress. Migration `0012_weight_goal` adds `weight_goal` and `target_weight` to `account_settings`; local SQLite databases get the columns at startup.
- `PUT /api/v1/settings` now changes only the fields sent, so saving one setting cannot overwrite another. Settings also load when the Dashboard opens, not just Settings.
- Add a Nuclear theme: dark gray backgrounds with a yellow-green (#b8ff1f) as the accent color. The logo mark becomes a radiation trefoil while the theme is active. Choose it under Settings → Themes.

## 23 November 2026

- Skip exercises with no logged sets in the History volume chart and count each workout once per exercise. Completed bodyweight sets can still show 0 kg.
- Show the two cable pushdown names as one Tricep pushdown in exercise search, including partial searches in the workout-day builder, and include both names' logged sets in progress.
- Make custom exercises private to the account that created them. Other accounts could find them, delete them, or relabel a catalogue exercise's muscle. Migration `0011_private_custom_exercises` gives each existing custom exercise to the one account that uses it. Back up before deploying.
- Add `scripts/backup-railway.ps1` to download a verified copy of the production database over `railway ssh`, since Railway's Hobby plan has no volume backups.
- Replace the Render deployment files with `docs/railway-deployment.md`, since Jern is hosted on Railway.
- Default `APP_ENV` to `production` and reject unknown values, so a missing setting cannot turn on development settings. Local development sets `APP_ENV=development`.
- Add a test where a second account tries every ID-based route against the first account's records. It found the shared custom exercises.
- Fix live workouts failing to save with HTTP 409 after leaving and reopening the app on Android. Saves now carry a device id, so a device can retry its own save after a lost response; saves from other devices still conflict. Adds the `workouts.last_writer_id` column (migration `0010_workout_last_writer`).
- Stop showing "TypeError: Failed to fetch" during workouts. Android often cuts the network for a backgrounded app, so the save sent on leaving can fail; it is now retried when the app returns instead.
- Make "Reload saved workout" load the saved copy from the server instead of reloading the page, which restored the same conflicting copy.
- Make Back behave like a native app. Android's Back gesture (and the browser Back button) used to close Jern from any screen. It now closes the open sheet, dialog, or menu first, then returns to the Dashboard, and only leaves the app from the Dashboard. Closing a note or routine with unsaved changes still asks before discarding them. This uses one temporary history entry and does not change the URL.
- Show a dark launch screen with the Jern mark when the app opens from the iPhone Home Screen, so it starts like a native app. Without these images iOS shows a plain screen first. The 26 images cover iPhone screen sizes from the iPhone SE through the iPhone 17 Pro Max and Air, in portrait and landscape. Each device downloads only the one that matches it. Regenerate them with `npm run generate:launch-images`.

## 22 November 2026

- Keep the workout search field, close button, and scrollable results above the mobile keyboard. Closing search returns focus and keeps the workout at the same scroll position.
- Fit Coach and text-entry dialogs to the space above the keyboard, and keep dashboard and More menu actions reachable on short displays.
- Give Home Screen installs a stable app identity, prefer fullscreen where supported, and keep the sign-in screen clear of phone cutouts. Document installation on iPhone and Android.
- Run mobile regression tests in iPhone WebKit and Android Chromium, including simulated keyboard resize and viewport panning.
- Stop iOS from zooming into the History search, calendar pickers, and other small fields when they are focused. In the Home Screen app there was no way to zoom back out. Pinch-zoom still works, and Android is unchanged.
- Keep the phone screen awake while a live workout is open, so it does not lock between sets. The screen sleeps normally on other pages, when editing a past workout, or when the system denies the request (for example in Low Power Mode).
- Refresh the dashboard, history, active workouts, and this month's calendar when the app returns after at least five minutes away. Installed apps resume instead of reloading, so the week view and stats could otherwise be out of date.
- Remove the grey tap flash, double-tap zoom on quick repeated taps, and long-press text selection on buttons. Buttons now dim briefly while pressed. These changes apply only on touch screens.
- Have Coach check recent working sets before suggesting an exercise weight. If no usable sets are logged, it can use a saved routine weight or explain how to choose a starting load.
- Shorten the weight advice instructions to reduce the input tokens sent with each Coach request.

## 20 November 2026

- Make the Playwright iPhone tests start Jern and use mock API responses, so GitHub Actions can verify the dashboard and mobile sign-out without a backend. Upload an HTML report for each run.
- Rework the repository README into features, training and progressive overload, the coach's AI pipeline, a quick start, and a technical overview with architecture diagrams, so new users can understand and run Jern from one page.
- Add a linked backend README so contributors can trace how the API, database, and integrations fit together and run the service locally.
- Add a Sign out button to mobile Settings so users can end their session from either Settings tab.

## 19 November 2026

**Scale desktop UI uniformly on large screens**

- Scale the whole app uniformly on screens larger than 1440 × 810 (for example 1440p and 4K monitors), so text, controls and charts keep the same proportions instead of small text with stretched panels.
- Keep full-height pages exact while scaled by dividing CSS viewport units by the zoom at build time. Smaller screens, phones and Safari are unchanged.

**Animate mobile More menu, lock static pages and add Playwright smoke test**

- Slide the mobile More menu up from the bottom bar when it opens and back down when it closes (0.2 s / 0.15 s, ease-in-out).
- Add a Playwright iPhone 17 WebKit smoke test that checks dashboard width and captures a screenshot.
- Lock fixed-height mobile pages (calendar, dashboard, history, coach) to the visible screen so they no longer scroll or bounce on Android and iOS browsers.

**Make mobile calendar static with inline day actions and label menu**

- Let the mobile month grid fill the free space on every screen size, place workout codes right under their dates, and show a Rest day row on empty days.
- Keep the mobile calendar static: open-planned and remove buttons sit beside the workout, a Label button beside the main action opens a label menu, and rows compact on shorter phones.

**Fix calendar move throttling and polish mobile layouts**

- Apply per-account limits to active sessions so background reads no longer use the sign-in quota and block calendar moves. Refresh each affected month once after a workout is moved.
- Show the mobile weekly plan as a bottom sheet with one row per day instead of an inline panel that overflowed the screen.
- Remove background dimming behind all popups, use a solid page background on phones so the status bar area matches the theme, and add hairline cells to the mobile calendar.

**Redesign mobile calendar with workout type codes and centered layout**

- Redesign the mobile calendar as a compact month grid with workout type codes (F, U, L, Ps, Pl…), label dots, a code legend and a flat selected-day section; routine and weekly planning moved to the ⋯ menu.

**Made dashboard on mobile follow the desktop design language**

- Simplify the mobile dashboard overview to the desktop's flat style: header, a divided stat grid and the week, with shorter stat captions.

**Tweaked mobile dashboard**

- Fit the mobile Progress page on one screen without its title, with a compact muscle card, refined spacing and chart dates clear of the divider.
- Stop Sets by muscle rows overlapping on mobile; the list now scrolls with full-height rows.

**Restored the original orange-brown as palette color to default theme**

- Restore the original orange-brown for below-goal steps and shorter sleep durations in both Default appearances.

**Tweaked dashboard and menu on mobile**

- Remove the background dimming behind the mobile More menu, keep the bottom bar tappable while it is open, and close the menu from any bar button.
- Fit the mobile dashboard overview on one screen without scrolling, with Log workout beside the week selector.

**Centered the mobile Resume icon and the AI Coach Stop response icon**

- Center the mobile Resume icon and the Coach stop-response icon.

**Tweaked Themes**

- Use vivid red for muscle heatmap highlights and the legend in Carbon Black, Midnight Blue, and Blackberry.

**Fixed calender drag and drop feature**

- Fix calendar workout drag and drop on desktop and mobile. Drag a workout to an empty day without shifting the calendar grid during the gesture.

**Fixed the mobile Sleep Last 7 days chart on mobile bars now follow the active theme**

- Match the mobile 7-day Sleep duration bars to the active theme, including nights below the weekly average.

**Add color themes and refine below-goal step colors**

- Add eight color themes with palette previews in Settings. Default remembers its Light or Dark preference, while each custom theme has a fixed appearance.
- Give below-goal steps a distinct color in every theme, including both Default appearances, on the daily progress bar and weekly chart.
- Revert an exercise swap to restore its original sets and notes, even after resuming a workout. The swap picker offers the last substitute for that exercise on the current device.

**Added Settings + Ai output preference**

- Show response-length save progress in the shared bottom-right indicator.
- Match the selected response length and appearance to the sidebar's rounded, muted green highlight.
- Add Settings to the desktop sidebar and mobile More menu. AI preferences save Brief, Normal, or Comprehensive per account and apply to new and retried Coach replies. The Themes tab switches between Light and Dark for the current device.

**Match status bar and page background to the app theme**

- Use the exact visible page colours (`#111a14` dark, `#f3f5f0` light) for the browser theme colour, page background and web app manifest, so the Android status bar and iOS overscroll areas blend into the app in both themes. The mobile dashboard backdrop now follows the theme instead of staying dark in light mode.
- Match the page background and browser theme colour to dark mode, so the iOS home-screen app no longer shows a light strip behind the Dynamic Island or when overscrolling. The saved theme is applied before the app loads, through a same-origin script that the existing Content Security Policy allows.

**Rework the Workout history layout so the page reads as one master/detail view**

- Rework the Workout history layout so the page reads as one master/detail view: the Sessions/Analysis switch now sits beside a smaller title with a session and volume summary, and search and the period filter sit above the list they filter.
- Show per-month session counts in the list and mark the selected session with the sidebar's soft green highlight instead of an outline.
- Give the session details a single scroll area instead of a boxed inner scroller, a divided stat row (exercises, sets, volume, duration), and grouped header actions: Log again, Edit session, and a menu for notes and deletion.
- Show each exercise's volume and set count on the right of its row, show notes as an inline card with a quick Add note button, and hide the one-line set summary while set details are expanded.
- Keep stats on one row on narrower desktops and use the same stat row and actions in the mobile session sheet.

## 18 November 2026

**Fixed the count-up animations for Current weight, Weekly volume, and Sessions**

- Keep dashboard metrics at full size throughout their count-up animations and hide the final value until the count finishes.

**Fixed the gap at 24:00 on Activity Chart. now the ring closes fully when the animation finishes**

- Close the Activity clock's sweep cleanly so the finished ring has no gap at midnight.

**On desktop, Edit goal now sits beside step progress and opens a compact dialog**

- Add all-time steps and days at the current target from synced Google Health history, and move desktop goal editing beside step progress.
- Show just the question in coach chats started from Health while keeping the selected readings available to the coach.

**Refine Health layouts and animate charts and headline metrics**

- Animate Health headline numbers and charts as views appear, including a clockwise Activity clock reveal. Today's active minutes count up only on page load.
- Enlarge the desktop Activity clock and show yesterday's active minutes in smaller text beside it.
- Move activity totals below the mobile clock so the chart can use more of the card width.
- Mark the saved daily goal with a dashed line on the seven-day Steps chart and show its label on desktop.
- Let the mobile Steps chart use the available height and make swiping consistent across Health tabs.
- Enlarge the mobile Activity clock and align the smaller active-minute total with the heading.
- Align the mobile Health action buttons with the two overview card columns.
- Move the mobile Health sync status beside the page title to free up vertical space.
- Bring the desktop charts to mobile Health, with steps, activity, and recovery
  charts grouped together on their respective tabs.

**Refine Health charts and add topic-based coach prompts**

- Show yesterday’s active minutes in a smaller summary above the Activity clock.
- Pin the Activity clock to yesterday with a fixed 24-hour face and refresh it at local midnight.
- Replace the Health Workouts tab with a rolling 24-hour activity clock for
  synced sleep, walking, and workouts. Use asleep stages for sleep duration and
  mark gaps as untracked.
- Refine the Ask coach dialog typography and let users dismiss it by clicking outside.
- Let users add a custom question when sharing a Health topic with the coach.
- Give shared primary buttons a flat green fill and white text, matching the
  selected Health tab in dark mode.
- Add an Ask coach dialog in the Health header that shares readings for one
  selected topic: Sleep, Activity, Steps, or Recovery.
- Remove the Recovery coach shortcut and show the selected baseline directly
  on the chart, with more room for the daily readings.
- Show a switchable HRV and resting heart rate line chart beneath the desktop
  Recovery baseline, with a reference line for the selected metric's average.

**Tweaked step graph colors**

- Use the low-sleep color for step bars and daily progress below the step goal.

**Overhauled Health frontend**

- Use the dashboard bar green consistently across Health charts and step progress.
- Match desktop sleep chart colors to mobile so nights below the seven-day
  average are easy to spot.
- Fill the available height on mobile Health with weekly summaries and compact
  daily readings. Combine recovery history in one view, bring goal editing
  into Steps Today, and paginate long lists. Show seven days of sleep in readable
  rows under the stage timeline, with a compact layout for shorter screens.
- Let the Health grid and charts grow with the desktop viewport so taller
  laptops and large monitors can use more of the screen. Limit chart height
  so daily trends stay readable at a glance.
- Restyle Health with a compact 2×2 desktop grid and a swipeable mobile overview.
  Use dashboard-style controls, surface goal and sleep-stage summaries, and keep
  trends and recorded activities accessible through labeled tabs.

## 17 November 2026

**Add Google Health integration and dashboard**

- Clarify Health setup requirements for the callback URL, complete encryption
  key and backend restart so environment changes enable the connection.
- Keep the Health connection screen compact with a small page title, one
  connection card and concise status; remove promotional and repeated copy.
- Add a dedicated Health page with daily steps and a personal goal, recorded
  activity, sleep stages and seven-day trends, plus HRV and resting heart rate.
  Share recovery summaries with the existing AI coach for advice without
  automatically changing training plans.
- Connect Google Health v4 with read-only consent, encrypted server-side tokens,
  refresh and disconnect controls, account-bound OAuth, private cached summaries
  and partial-permission handling. Add database migration and Cloud setup guide;
  live access requires deployment credentials and Google authorization.

## 12 November 2026

**Screen coach output instead of user prompts**

- Remove the separate coach input-classification gate. Screen complete generated
  replies and tool batches before release or execution, retain whole-request
  refusals, and withhold output when screening is unavailable.

**Include chat history and proposals in coach topic screening**

- Include chat history and previously displayed workout proposals in coach topic
  screening so follow-up questions retain their meaning, with bounded context
  for long chats and the existing ownership and topic restrictions preserved.
- Screen tool-only coach steps in the context of the accepted request, retry
  uncertain output once before any tools run, and avoid asking users to clarify
  clear training requests when internal output screening is uncertain.
- Answer implicit training requests and general health questions directly with
  cautious, non-diagnostic guidance; retain coding, mixed-topic and role-override
  refusals. Render coach equations with accessible math in live and saved replies,
  and keep calculation results readable in plain text.
- Interpret short coach requests in their workout context and combine confidence
  across allowed topics to reduce unnecessary clarifications while retaining
  independent checks for unrelated tasks, coding and role overrides.
- Group changelog entries by the date changes were made and update repository
  instructions to use dated headings for future changes.

**Fix mobile profile photo and refresh Jern app icons**

- Show the signed-in Google profile photo in the mobile dashboard header, with
  an initial fallback when no photo is available or loading fails.
- Give Android install icons distinct Jern filenames so browsers can detect the
  new monogram instead of retaining icons cached before the rebrand.

**Fixed demo dashboard**

- Fix demo dashboard squeezing and overlapping controls by moving demo tools into
  the sidebar and hiding unavailable weight-entry controls.

**Rebranded to Jern**

- Refine the Jern identity with a shared geometric SVG monogram and bold wordmark
  across sidebar, mobile and sign-in, with theme-aware colors and matching app icons.
- Rebrand the app to Jern across desktop/mobile headers, sign-in, browser and
  install metadata, icons, API messages, coach prompts and topic policy, and docs.
  Keep existing database paths, session cookies and deployment service IDs for
  compatibility with saved data and running environments.

**Fix workout autosave revision conflicts**

- Retain acknowledged workout revisions when reopening the logger and coordinate
  background saves with autosave/finish so the client does not conflict with its
  own successful writes. Preserve revision checks against external changes.

**Allow coach capability and usage questions in Jev topic policy**

- Allow questions about the coach's capabilities, supported topics and usage by
  meaning, including contextual follow-ups after refusals; align Gemini's prompt
  and add evaluation cases while retaining coding and mixed-request restrictions.

**Add TypeSafe Jev topic guardrails for the AI coach**

- Remove temporary classifier terminal prints and the phone-preview category
  watcher after debugging; retain structured diagnostic file logging.
- Include the safe classifier failure reason in terminal debug output so a missing
  SDK or configuration issue can be distinguished from a topic classification.
- Show backend category output live in the phone-preview terminal instead of
  leaving redirected debug prints visible only in its log file.
- Print the detected Jev category to the backend terminal for debugging, without
  chat content or secrets; print `unavailable` when classification fails.
- Add independent TypeSafe Jev input/output topic checks before coach replies or
  model-directed tools are released, with clarification for uncertainty and logged
  degraded enforcement on technical failures (fail open).
- Buffer and screen generated tool arguments and conversation summaries; add
  backend-only classifier settings, policy tests and an optional synthetic live evaluation.

**Harden authentication, workout saves, and demo access**

- Ignore the root `AGENTS.md` file so repository instructions stay local.

## 1.0 — 11 November 2026

### Security fixes — 11 November 2026

These changes have been implemented and verified locally. Railway proxy
configuration and production deployment are pending.

### Versioning and maintenance

- Establish version 1.0 as the changelog baseline and set the package version to 1.0.0.
- Require a changelog update with every future repository change. Record changes
  under Unreleased until a version is assigned.

| Issue | What solved it |
| --- | --- |
| The next account could see the previous user's workout draft. | Drafts are stored per account. Ownership is verified before restoration, and old saves are stopped when accounts change. |
| A copied login cookie worked after logout. | Sessions are tracked in the database and revoked on logout, invalidating copied cookies. |
| An old autosave could overwrite a finished workout. | Workout revisions reject outdated saves. Draft saves cannot change completed workouts. |
| A coach proposal could run twice. | Confirmation and rejection compete for one atomic database transition, allowing one action to win. |
| Forged IP headers could bypass the demo rate limit. | Forwarding headers are accepted only from configured trusted proxies, and Nginx replaces visitor-supplied values. Railway's actual trusted addresses still require configuration. |
| Demo history became increasingly expensive to load. | History loads in pages, exercises and sets load in batches, and progress calculations use bounded queries. |
| A routine could be moved into another account's folder. | The API and database enforce folder ownership. The migration repairs existing invalid links while preserving routine contents. |
| Origin checks could trust a forged hostname. | Cookie-authenticated writes require an explicitly approved origin. Missing, hostile, and lookalike origins are rejected. |
| Dependencies had reported vulnerabilities. | Compatible patched versions were installed and locked. Both dependency audits passed. |

### Related reliability fixes

- Preserve acknowledged workout revisions during later edits and background saves.
- Keep unsynced local input available when a server revision conflict occurs,
  with an option to reload the saved workout.
- Advance workout revisions when moving completed workouts in the calendar.
- Offer a retry when server logout cannot be confirmed.
- Keep demo history search filters independent of dashboard activity.
- Load calendar workout details even when they fall outside the loaded history page.
- Preserve Unicode case-insensitive search and prevent duplicate history rows
  when loading more results.
- Add the real Nginx/Uvicorn security checks to CI.

### Upgrade notes

- Users must sign in again after upgrading.
- The legacy shared browser draft cache is removed because its owner cannot be
  established. Unsynced edits held only in that cache may be lost. Server-saved
  active workouts remain resumable.
- Database migration `0006_security_boundaries` is required. Back up the database
  and deploy the frontend and backend together.
- Demo charts describe loaded sessions. Session and volume totals cover the full
  filtered history. Demo exercise progress covers the latest 100 completed workouts.

### Verification

- 148 frontend tests passed.
- 92 backend tests passed in Linux/Python 3.12.
- Production builds and container configuration checks passed.
- Real Nginx/Uvicorn tests passed session revocation and forwarded-IP protections.
- Both dependency audits passed. Lint completed successfully with warnings.
- Real mobile devices and production release checks remain pending.

See the [security remediation report](docs/security-remediation.md) for migration,
proxy configuration, verification details, and recovery instructions.
