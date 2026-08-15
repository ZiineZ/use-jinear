# Autopilot iPhone companion

This is a thin native client for immediate capture and execution. It includes:

- one-time pairing with the local Jinear session
- native voice capture
- a Siri and Shortcuts App Intent
- a Share Sheet extension for links and selected text
- the current block, start, done, snooze, and blocked actions
- one start notification and a Lock Screen or Dynamic Island Live Activity

## Generate the Xcode project

On a Mac with Xcode and XcodeGen installed:

```sh
cd ios-companion
xcodegen generate
open JinearAutopilotCompanion.xcodeproj
```

Choose your Apple development team for all three targets. Keep the App Group and Keychain
Sharing values identical across the app, widget, and Share extension. For local device tests,
run Jinear on a computer reachable from the iPhone and enter that computer's LAN address,
for example `http://192.168.1.10:8080`.

Generate the eight-character code from the System card in the web app, then pair the phone.
The code expires after ten minutes and can be used once. The resulting random device token is
stored in the iOS Keychain and can be replaced by pairing again.

The Swift targets cannot be compiled on Windows. Project generation, signing, microphone,
Siri, Share Sheet, notification, and Live Activity behavior must be verified in Xcode on a Mac
and on a physical iPhone.
