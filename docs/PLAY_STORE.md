# Publishing bloodlink on Google Play

A step-by-step checklist, with ready-to-paste listing text and suggested answers for Google's
forms.

The **Data Safety** answers and the **declarations** below are recommendations based on what the
app does. You are responsible for what you submit, so confirm them with your lawyer. Google
decides whether an app is approved; nothing here guarantees it.

## 0. Decide these first (they are hard or impossible to change later)

- [ ] **Application ID**
  - Currently `com.bloodlinkapp.bloodlink`, a placeholder.
  - Change it to a domain you control, e.g. `in.yourcompany.bloodlink`, in `mobile/android/app/build.gradle.kts` (`applicationId` and `namespace`).
  - Also rename the Kotlin package folder under `android/app/src/main/kotlin/`.
  - **It can never change after the first upload.**
- [ ] **Upload key:** create it and back it up (see DEPLOY.md §5). Use **Play App Signing** (the default), so a lost upload key can be reset.
- [ ] **App name:** check that "bloodlink" isn't trademarked or already taken in your market.
- [ ] **Account type:** register the Play Console account as an **organization** (needs a D-U-N-S number).
  - Google gives health-related apps more scrutiny, and an organization account looks more trustworthy to blood banks.
  - New *personal* accounts must run a closed test with at least 12 testers for 14 days before going to production.

## 1. Before the first upload

- [ ] **Server:** the backend is running over HTTPS (DEPLOY.md §2) with `APP_ENV=prod`.
- [ ] **SMS:** DLT-registered SMS template and MSG91 configured (DEPLOY.md §3).
- [ ] **Firebase:** project created; `FIREBASE_*` variables set in GitHub (DEPLOY.md §4).
- [ ] **Privacy policy:**
  - Reviewed by a lawyer, `[brackets]` filled in, published at a public URL.
  - That URL set as the `PRIVACY_POLICY_URL` GitHub variable.
- [ ] **Account deletion on the web:** Google requires a web link where users can request deletion. Use your web app URL; donors can sign in there and use **Account → Delete my account**.
- [ ] **App icon and visuals:**
  - Replace the default Flutter icon (`mobile/android/app/src/main/res/mipmap-*`).
  - Prepare a 512×512 icon, a 1024×500 feature graphic, and at least 2 phone screenshots. You can start from `docs/screenshots/app/`.
- [ ] **Version:** bump it in `mobile/pubspec.yaml` (`version: 1.0.0+1`); the `+N` build number must increase with every upload.
- [ ] **Build:** push to GitHub and download `app-release.aab` from the CI run's artifacts. It must be signed with your upload key: check that the run did **not** show "No signing secrets".
- [ ] **Device test:** install `app-release.apk` on 2–3 real phones, including one older Android device. Test logging in, consent, profile, receiving a request (with and without notifications), accepting, staff stock entry, and account deletion.

## 2. Store listing (draft text)

**App name:** bloodlink: Blood Donor Alerts

**Short description (80 characters max):**
> Get alerted when a blood bank near you needs your blood group. Donate in time.

**Full description:**
> bloodlink connects volunteer blood donors with registered blood banks nearby, before shelves run empty.
>
> FOR DONORS
> • Register in two minutes with your mobile number
> • See when you are eligible to donate again (90 days for men, 120 for women)
> • Get notified only when a nearby blood bank needs your blood group
> • Accept or decline with one tap. Your number is shared with the bank only if you accept
> • Pause requests any time, download your data, or delete your account
>
> FOR BLOOD BANKS
> • Record units received, issued and discarded in seconds
> • See a 72-hour shortage outlook for every blood group
> • Ask the most suitable nearby donors to come in, and see who is on the way
> • Fair by design: no donor is asked more than four times a month
>
> bloodlink is not an emergency service. In a medical emergency call 112 or 108.
> Blood banks make all medical decisions; donors are screened at the blood bank before donating.

**Category:** Medical. **Tags:** blood donation, health.
**Contact email:** [support email]. **Website:** [your website]. **Privacy policy:** [URL].

## 3. App content declarations (Play Console → Policy → App content)

| Form | Suggested answer |
|---|---|
| Privacy policy | Your published URL |
| Ads | No ads |
| App access | Login required. Give reviewers a demo staff account and demo donor account. See "Reviewer access" below. |
| Content rating (IARC) | Questionnaire, category "Reference, News, or Educational" / health; no violence, no user-to-user chat, shares user location approximately. Expect a rating of Everyone / 3+. |
| Target audience | **18 and over only** |
| News app | No |
| Government app | No, unless a government body publishes it |
| Financial features | None |
| Health apps | Declare **"Medical: blood donation / donor coordination"**. The app does not diagnose, treat or monitor conditions, and does not use Health Connect. |
| Data safety | See section 4 |
| Account deletion | In-app: Account → Delete my account. Web: [web app URL], sign in → Account → Delete my account. |

**Reviewer access:**
- Reviewers can't receive Indian SMS codes.
- One option is to run a separate **review** server with `APP_ENV=dev` and the demo city seeded. Even then, the login code only appears on screen when the server is in dev mode, which isn't suitable for a production build.
- The cleaner option is a dedicated reviewer phone number on your SMS provider with a fixed code. That needs a small server change, such as an allow-listed test number. **This is not built yet.**
- Decide which approach you'll use before submitting.

## 4. Data Safety form (suggested answers)

**Does your app collect or share user data?** Yes.
**Is all data encrypted in transit?** Yes (HTTPS only; Android release builds block plain HTTP).
**Can users request deletion?** Yes, in the app and on the web.

| Data type (Google's category) | Collected | Shared* | Optional? | Purpose |
|---|---|---|---|---|
| Personal info → Name | Yes | No* | Required for donors | App functionality, account management |
| Personal info → Phone number | Yes | No* | Required | Account management, app functionality |
| Health and fitness → Health info (blood group, donation dates, eligibility) | Yes | No* | Required for donors | App functionality |
| Personal info → Other info (sex, date of birth) | Yes | No | Required for donors | App functionality (eligibility rules) |
| Location → Approximate location | Yes | No | Required for donors (GPS optional; can pick a city) | App functionality |
| App activity → Other actions (requests accepted or declined) | Yes | No | Required | App functionality, analytics to improve matching |
| Device or other IDs (push token) | Yes | No | Optional | App functionality (notifications) |

\* **Sharing:** a donor's name and number go to a blood bank only when the donor taps **"I can
donate"**. Google exempts transfers the user initiates and reasonably expects from the "shared"
declaration. Confirm with your lawyer whether you rely on that exemption or declare the data as
shared with blood banks for app functionality. **Service providers** (hosting, MSG91, Firebase)
are processors, not "sharing".

**Not collected:** precise location, contacts, photos, files, financial info, messages, web
browsing, audio.

## 5. Permissions you will be asked to justify

| Permission | Why |
|---|---|
| `INTERNET` | Talk to the bloodlink server |
| `ACCESS_COARSE_LOCATION` | Optional "Use my location" for the donor's approximate area. Precise location is not requested. |
| `POST_NOTIFICATIONS` | Urgent blood-request alerts (Android 13+ asks the user) |

## 6. Release track plan

1. **Internal testing:** you and your team, up to 100 testers, available within minutes.
2. **Closed testing:** your pilot blood bank's staff and 20–50 volunteer donors, for at least 14 days. Fix what they find.
3. **Production:** staged rollout at 10% → 50% → 100% while watching crashes (Play Console → Android vitals) and server logs.

## 7. After launch

- Answer user reviews and grievances (the Grievance Officer timelines are in the privacy policy).
- When the privacy policy changes:
  1. Bump `POLICY_VERSION` (server) and the policy's version line together.
  2. Donors will be asked to consent again.
  3. Update the Data Safety form if the data collected changed.
- Retrain and validate the forecast model on a partner bank's real history before switching that bank from `rule` to `model` (`banks.forecast_method`). Don't market forecast accuracy figures from the synthetic data.
