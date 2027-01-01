# TABULA initial qualification

Proposal only; audited main fc0ab5e8ce46fe374966d1a9500016c49b4367e5. Local Python 3.12.16: 6 tests passed, deterministic output compared byte-for-byte on repeated runs. Separate test oracle uses inverse permutation with exhaustive single/double erasures on fresh fixture. Node DOM-stub visual test: 8 state assertions passed. Attempted actual headless Chromium: unavailable executable, browser layout unqualified. Independent exact-head reviewer not yet obtained; existing full CI not run, no merge/admission. All fixtures synthetic and in memory.

Source SHA-256:
- pilot.py: 8d893f99b67d9febc675b711dc10195fc57bde2e26b0c7b8f22a95519bac2b70
- test_pilot.py: 639bec1403a6c2370f58f7de3f6d443793f02172067f4d557e9879b25ee9c24a
- evidence.json: 1b6cbb5960fe8146ba884863953d538aa965eb2146ae7d2f13278961e857cd7f
- docs/athena-library/TABULA.html: 83d320939d7cefc014c63203e61938e5f42bf0ea01b1eac0c7716808c2748f31

No GitGuard on hosted workspace. Do not change host settings. Only publish a branch/PR with owner-approved connector exception or verified GitGuard. Owner research decision distinct from publication permission. Retain issue #104 and exact source identities.

Publication authorization: owner instructed `Submit it yourself` following the explicit connector-only proposal-PR exception request. Isolated branch and pull request only; no merge, research activation or host GitGuard change. Independent review and CI remain outstanding.
