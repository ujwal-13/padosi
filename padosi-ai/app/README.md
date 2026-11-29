# Padosi app (Flutter: Android, iOS, web)

Customer "Next stop?" flow + merchant "My shop" tab for Casserts. Coded against `../API.md` v1.0.

## Run
```
flutter pub get
flutter run -d chrome                     # web, backend at http://localhost:3000
adb reverse tcp:3000 tcp:3000; flutter run   # Android phone or emulator, backend at http://localhost:3000
flutter run -d <iphone-simulator>         # iOS (macOS + Xcode only), backend at http://localhost:3000
flutter build apk --debug                 # -> build/app/outputs/flutter-apk/app-debug.apk
```
Options: `--dart-define=PADOSI_API=http://192.168.1.5:3000` (real phone on Wi-Fi), `--dart-define=PADOSI_MOCK=true` (sample data, no backend).
At startup the app checks `/health`; if the backend is down it falls back to built-in sample data (banner at the top). Settings (gear icon) switch Auto / Live / Sample data, the backend address, light/dark, and "Preview as a newly joined shop".

## Layout
- `lib/widgets/thinking_orb.dart`: `ThinkingOrb` (CustomPainter, respects reduced motion) + `ThinkingPanel` (orb + live stage text).
- `lib/data/api.dart`: `PadosiApi` + `LiveApi` (polls `/next-stop/:id` for stages). `mock_api.dart`: sample data and demo switches.
- `lib/state/providers.dart`: Riverpod providers; the recommendation is polled while "Awaiting partner approval".
- `lib/screens/customer/`, `lib/screens/merchant/`.

Demo switches (tune icon on the Pay tab, sample-data mode): no partner open, partner pauses on pick; "Expire this pass now" works in both modes.
