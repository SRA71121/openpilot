#pragma once

// Smart Eco fork: the 12V Charging Notes and the 12V Load Test Notes.
// Shown in a scrollable pop-up from Settings, Service, Monthly vehicle check and from the night-before reminder.

#include <QPushButton>
#include <QString>
#include <QTextDocument>
#include <QTimer>
#include <QWidget>

#include "common/params.h"
#include "selfdrive/ui/qt/widgets/input.h"
#include "selfdrive/ui/ui.h"

namespace battery_guides {

// yellow highlight, black text (same look as the "DO NOT charge" notes)
// phone = the plain-text copy sent to the phone (no colors there, so highlighted lines get a warning marker)
inline QString mark(const QString &html, bool phone = false) {
  if (phone) return "\u26A0\uFE0F " + html;
  return "<span style=\"background-color:#FFD000; color:#000000;\">&nbsp;" + html + "&nbsp;</span>";
}

inline QString heading(const QString &text, bool phone = false) {
  if (phone) return "<br>" + text.toUpper() + "<br>";
  return "<b style=\"font-size:52px; color:#FFFFFF;\">" + text + "</b><br>";
}

inline QString warningBlock(bool phone = false) {
  return (phone ? QString("\u26A0\uFE0F READ EVERY STEP BEFORE YOU START.<br>")
                : QString("<b style=\"font-size:50px; color:#FF2D2D;\">READ EVERY STEP BEFORE YOU START.</b><br><br>")) +
         heading("Warning: batteries can explode", phone) +
         "A charging battery gives off hydrogen gas, which can explode from a spark or flame. Battery acid burns skin and eyes.<br>"
         "&bull; Wear eye protection.<br>"
         "&bull; No sparks, flames or smoking near the battery.<br>"
         "&bull; Charge only where there's good airflow.<br>"
         "&bull; Never charge a frozen battery.<br><br>";
}

inline QString disclaimer(bool phone = false) {
  return (phone ? QString("<br>") : QString("<span style=\"font-size:36px; color:#9A9A9A;\">")) + "These notes are general information, not professional advice. Always follow the "
         "instructions from your battery charger's maker and your vehicle's owner's manual; if they differ from these notes, follow "
         "them. You are responsible for working safely. If you're not sure about any step, have a professional do it." +
         (phone ? QString() : QString("</span>"));
}

inline QString chargingGuide(bool phone = false) {
  return heading("12V Charging Notes", phone) + "<br>" + warningBlock(phone) +
         mark("<b>Don't plug in your vehicle's high-voltage charger while the 12V charger is charging the battery.</b>", phone) + "<br><br>" +
         "Plugging in your vehicle's high-voltage charger <b>DOES NOT</b> fully charge the 12V accessory battery. "
         "(That's why you need to charge it with a battery charger before any testing takes place.)<br><br>" +
         heading("Steps", phone) +
         "1. Turn the car off and unplug the high-voltage charger.<br><br>"
         "2. Make sure the battery charger is unplugged from the wall and turned off.<br><br>" +
         heading("Before you connect: check for corrosion", phone) +
         "Look at both battery posts and both cable clamps. White, green or blue crust, or dull, pitted metal, means they need cleaning. "
         "Cleaning means disconnecting the battery, so follow Step 2 of the 12V Load Test Notes to do it safely. "
         "Clean contact matters: a dirty connection can make a good battery look weak.<br><br>"
         "3. Connect the charger's <b style=\"color:#FF2D2D;\">red</b> clamp to the battery's <b>positive (+)</b> post.<br><br>"
         "4. Connect the charger's <b>black</b> clamp to bare, unpainted metal on the car's frame or engine-bay bracket, "
         "<b>not</b> to the battery's negative (−) post.<br><br>"
         "5. Plug in the charger and turn it on. Set it to your vehicle's battery type. Check the label on the battery; don't guess.<br><br>" +
         (Params().get("Battery12VType") == "1"
            ? mark("<b>Your Battery Type is set to LiFePO4.</b> Use a charger with a LiFePO4 setting, never a repair or desulfate mode, and "
                   "don't charge it below 32\u00B0F.", phone) + "<br><br>"
            : QString()) +
         "6. Let it charge overnight, until the charger shows full or float.<br><br>"
         "7. In the morning, unplug the charger from the wall first. Then remove the black clamp, then the red clamp.<br><br>" +
         mark("8. Only plug the high-voltage charger back in after the 12V charger is "
              "<b style=\"color:#D00000;\">fully disconnected</b>.", phone) + "<br><br>" +
         disclaimer(phone);
}

inline QString loadTestGuide(bool phone = false) {
  return heading("12V Load Test Notes", phone) + "<br>" + warningBlock(phone) +
         heading("Why it can't be tested in the car like a gas car", phone) +
         mark("In an EV, the car's DC-DC converter charges the 12V battery whenever the car is on, including during a test. "
              "That can hide a weak battery, and the test may make the car log faults.", phone) + "<br>"
         "The battery has to come out of the car to be load tested.<br><br>" +
         heading("Step 1: Charge it fully first", phone) +
         "Follow the 12V Charging Notes the night before. A battery that isn't fully charged can fail a load test even when it's fine.<br><br>" +
         heading("Step 2: Remove the battery", phone) +
         "1. Take off rings, watches, and metal jewelry.<br><br>"
         "2. Turn the car off, unplug the high-voltage charger, and close the doors. Wait at least 10 minutes so the car's systems go to sleep.<br><br>"
         "3. " + mark("<b>Disconnect the negative (−) cable first,</b>", phone) + " then the positive (+).<br><br>"
         "4. " + mark("<b>Isolate the cable clamps right away.</b>", phone) + " Wrap each loose clamp, especially the <b>positive (+)</b>, in a thick, "
         "dry rag secured with tape, or several tight wraps of electrical tape. Then tie the cables back so they can't touch each other or "
         "any metal on the car. A clamp that touches the other clamp or the frame can short out, causing sparks, burns, or damage to the "
         "car's electronics.<br><br>"
         "5. Remove the hold-down and lift the battery out, keeping it upright. It's heavy.<br><br>" +
         heading("Step 3: Let it rest", phone) +
         "Let the battery sit indoors at room temperature for 2–3 hours. A cold battery can test weak when it isn't.<br><br>" +
         heading("Step 4: Have it tested out of the car", phone) +
         "Take it to an auto parts store and have it load tested on its own. Bring the ratings from the battery's label. "
         "If the result is \"charge and retest,\" that isn't a fail: charge it fully and test it again.<br><br>" +
         heading("Step 5: Put it back (or install a new one)", phone) +
         heading("Before you reconnect: check for corrosion", phone) +
         "Look at both battery posts and the inside of both cable clamps. White, green or blue crust, or dull, pitted metal, means they "
         "need cleaning. Clean them with a battery terminal brush until they're bright metal. Do one clamp at a time and rewrap it when "
         "you're done. Clean contact matters: a dirty connection can make a good battery look weak.<br><br>"
         "1. Set it in place, upright, and secure the hold-down.<br><br>"
         "2. Unwrap the <b>positive (+)</b> clamp only. " + mark("<b>Connect the positive (+) cable first.</b>", phone) + "<br><br>"
         "3. Then unwrap the <b>negative (−)</b> clamp and " + mark("<b>connect it last.</b>", phone) + " Tighten both clamps snugly.<br><br>"
         "4. <b>Optional:</b> after both clamps are connected and tightened, coat each connection with conductive grease. It helps keep "
         "corrosion from coming back, so you won't have to touch the battery again later.<br><br>"
         "5. Some car settings may reset after the battery has been disconnected. That's normal.<br><br>" +
         heading("If you replace it, charge the new one first", phone) +
         "A new battery may have sat on a store shelf for months. Charge it fully with a battery charger before you install it.<br><br>" +
         heading("Not comfortable doing this yourself?", phone) +
         "An auto parts store or a mechanic can remove, test, and replace the battery for you. There's no shame in it. This is work "
         "where tired hands or one slipped tool causes real damage.<br><br>" +
         heading("Before you buy a replacement", phone) +
         "Your car's 12V battery may be a less common size that many stores don't keep in stock, and in-store prices can run higher. "
         "If you're not in a hurry, compare prices online first. If you're stuck and need it today, the store is fine.<br><br>" +
         disclaimer(phone);
}

// Setup steps for Phone notifications (Settings, Service). Shown on the comma only.
inline QString phoneSetupGuide() {
  return heading("Phone Setup Notes") + "<br>" +
         "<b>1. Get the free ntfy app on your phone.</b><br>"
         "&bull; Android: open the Google Play Store and search <b>ntfy</b>.<br>"
         "&bull; iPhone: open the App Store and search <b>ntfy</b>.<br>"
         "No account or sign-up needed.<br><br>"
         "<b>2. On the comma:</b> Settings, Service, Phone notifications. Turn the switch on, then tap <b>Set Up</b>. "
         "The comma suggests a private channel name. Write it down exactly, or keep the screen open.<br><br>"
         "<b>3. In the ntfy app:</b> tap <b>+</b> (Subscribe), type the same channel name <b>exactly</b>, and tap <b>Subscribe</b>.<br><br>"
         "<b>4. Allow notifications</b> for ntfy when your phone asks.<br><br>"
         "<b>5. On the comma:</b> tap <b>Test</b>. Within a minute, \"Test from your comma\" should show up on your phone.<br><br>" +
         mark("<b>Keep the channel name private.</b> Anyone who knows it can read your car's reminders. Don't use something simple like your name.") +
         "<br><br>" + heading("Not getting the test message?") +
         "&bull; The comma needs internet: Wi-Fi, or a SIM with data.<br>"
         "&bull; Check that the channel name matches exactly. Capital letters count.<br>"
         "&bull; Check that notifications for ntfy are turned on in your phone's settings.<br><br>"
         "Some iPhone users report notifications can be slower or less reliable than on Android, so the test matters there.<br><br>" +
         heading("No Wi-Fi where you park? Use your phone's hotspot.") +
         "Your phone can share its connection with the comma as a Wi-Fi network. Notifications only go out over Wi-Fi.<br><br>"
         "1. <b>On your phone,</b> turn on the hotspot in your phone's settings: <b>Personal Hotspot</b> on iPhone, "
         "<b>Mobile Hotspot</b> or <b>Hotspot &amp; tethering</b> on Android.<br><br>"
         "2. <b>On the comma:</b> Settings, Network. Pick your phone's hotspot name and enter its password.<br><br>"
         "3. After the first time, the comma reconnects on its own whenever your hotspot is on.<br><br>"
         "Notifications use very little data.<br>" +
         mark("<b>Software updates are large downloads.</b> Check your data plan before updating over a hotspot. Some plans don't include hotspot use.");
}

enum Guide { CHARGING, LOAD_TEST };

inline QString guideHtml(Guide g, bool phone = false) {
  return g == CHARGING ? chargingGuide(phone) : loadTestGuide(phone);
}

// Plain text for the phone (phone_notifyd reads these from memory params)
inline QString guideText(Guide g) {
  QTextDocument doc;
  doc.setHtml(guideHtml(g, true));
  return doc.toPlainText().trimmed();
}

inline void publishPhoneCopies() {
  Params mem("/dev/shm/params");
  mem.put("BatteryGuideChargingText", guideText(CHARGING).toStdString());
  mem.put("BatteryGuideLoadTestText", guideText(LOAD_TEST).toStdString());
}

// Phone notifications only go out over Wi-Fi (a phone hotspot counts; a SIM in the comma doesn't)
inline bool wifiConnected() {
  const SubMaster &sm = *(uiState()->sm);
  return sm.rcv_frame("deviceState") > 0 &&
         sm["deviceState"].getDeviceState().getNetworkType() == cereal::DeviceState::NetworkType::WIFI;
}

// A scrollable page with "Send to Phone" (grayed out off Wi-Fi). kind: what phone_notifyd sends.
inline void showSendable(const QString &html, const QString &kind, QWidget *parent) {
  ConfirmationDialog dlg(html, QObject::tr("Send to Phone"), QObject::tr("Close"), true, parent);
  QPushButton *send = dlg.findChild<QPushButton*>("confirm_btn");
  QTimer wifiTimer;
  auto refresh = [send]() {
    if (!send) return;
    const bool on = wifiConnected();
    send->setEnabled(on);
    send->setText(on ? QObject::tr("Send to Phone") : QObject::tr("Connect to Wi-Fi to send"));
    send->setStyleSheet(on ? "" : "background-color: #3A3A3A; color: #8A8A8A;");
  };
  refresh();
  QObject::connect(&wifiTimer, &QTimer::timeout, refresh);
  wifiTimer.start(1000);
  if (!dlg.exec()) return;
  Params params;
  if (!params.getBool("PhoneNotify") || params.get("PhoneNotifyChannel").empty()) {
    ConfirmationDialog::alert(QObject::tr("Turn on Phone notifications first: Settings, Service, Phone notifications."), parent);
    return;
  }
  Params("/dev/shm/params").put("PhoneNotifySendGuide", kind.toStdString());
  ConfirmationDialog::alert(QObject::tr("Sent. It should show up in the ntfy app on your phone shortly."), parent);
}

inline void show(Guide g, QWidget *parent) {
  showSendable(guideHtml(g), g == CHARGING ? "charging" : "load_test", parent);
}

}  // namespace battery_guides
