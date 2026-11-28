# bloodlink Privacy Policy

> **DRAFT for legal review. Not legal advice.** Written for the Digital Personal Data Protection
> Act, 2023 (India) and Google Play's User Data policy. A qualified lawyer must review it, and you
> must fill in every `[bracketed]` item, before you publish it.

**Version:** 2026-11. This must match `POLICY_VERSION` in `src/bloodapp/consent.py`; donors are asked to consent again when it changes.
**Effective date:** [date]

## 1. Who we are

bloodlink is operated by **[legal entity name]**, [registered address] ("we", "us"). We are the
Data Fiduciary for the personal data described here.

**Grievance Officer:** [name], [email], [phone]. We acknowledge grievances within [48 hours] and
resolve them within [30 days].

## 2. What bloodlink does

bloodlink helps registered blood banks see likely shortages early and ask suitable volunteer
donors nearby to donate. **bloodlink is not an emergency service.** In a medical emergency, call
**112** or **108**.

## 3. Personal data we collect

| Data | Why | Source |
|---|---|---|
| Mobile number | Login with a one-time code. Shared with a blood bank only after you accept its request. | You |
| Name | So the blood bank can greet and identify you when you arrive | You |
| Blood group | To match you with compatible requests | You (verified by a blood bank when you donate) |
| Sex and date of birth | To apply donor eligibility rules (age 18–65; 90/120 days between donations) | You |
| Approximate area (rounded to about 1 km) | To contact donors near the blood bank | You (GPS with your permission, or a city you choose) |
| Last donation date and number of donations | Eligibility, and to avoid asking too often | You and blood banks where you donate |
| Requests you received and your answers | To run requests, limit how often you are contacted, and improve matching | The app |
| Notification token | To send request alerts, if you allow notifications | Your device |
| Blood-bank staff: name, work mobile, blood bank | Staff accounts and audit trail | Your administrator |
| Security logs (actions, time, IP address) | Security, fraud prevention, audit | The app. IP addresses are removed after 180 days. |

We do not collect your exact address, contacts, photos, or any medical records beyond the above.

## 4. Consent

We process donor data only with your consent, which you give in the app. It is recorded with the
date and this policy's version. There are two separate consents:
- **Donor matching:** required to be a donor.
- **Notifications:** optional.

You can withdraw either at any time in **Account**. Withdrawing matching consent stops all requests
immediately.

## 5. Who sees your data

- **Blood banks:**
  - Before you accept a request, a bank sees only your initials, blood group, approximate distance and likelihood of responding.
  - **Only after you accept** does that bank see your name and mobile number.
- **Service providers (processors)** acting on our instructions:
  - [hosting provider, India region] for servers and the database
  - MSG91 for SMS login codes
  - Google Firebase Cloud Messaging for notifications
- **Authorities**, where Indian law requires it.

We do not sell personal data or use it for advertising.

## 6. How long we keep it

- **Your account and profile:** until you delete them.
- **Login codes:** deleted within 1 day.
- **Security log IP addresses:** removed after 180 days.
- **After you delete your account:** we erase your name, number and donor profile. Statistics we keep (for example, "a donor accepted a request") no longer identify you.

## 7. Your rights

Under the DPDP Act you can:
- access your data: **Account → Download my data**
- correct it: **Account → Edit profile**
- erase it: **Account → Delete my account**, also available by signing in at [web app URL]
- withdraw consent
- nominate someone to exercise your rights
- complain to our Grievance Officer, and then to the Data Protection Board of India

## 8. Children

bloodlink is for people aged 18 or over. We do not knowingly register anyone younger. The app
does not allow donors under 18.

## 9. Security

We protect your data with:
- encryption in transit (HTTPS)
- an encrypted session token on Android
- one-time login codes stored only as hashes
- role-based access, with each blood bank seeing only its own data
- rate limiting
- an audit log of sensitive actions

## 10. Where data is stored

On servers in India ([provider, region]).

## 11. Changes

We will notify you in the app before material changes. Where a change needs new consent, we will
ask for it.

## 12. Contact

[email] · [address]
