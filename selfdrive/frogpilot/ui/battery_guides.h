#pragma once

// Smart Eco fork: the 12V Charging Guide and the Battery Load Test Guide.
// Shown in a scrollable pop-up from Settings (12V Battery Monitor) and from the night-before reminder.

#include <QString>
#include <QWidget>

#include "selfdrive/ui/qt/widgets/input.h"

namespace battery_guides {

// yellow highlight, black text (same look as the "DO NOT charge" notes)
inline QString mark(const QString &html) {
  return "<span style=\"background-color:#FFD000; color:#000000;\">&nbsp;" + html + "&nbsp;</span>";
}

inline QString heading(const QString &text) {
  return "<b style=\"font-size:52px; color:#FFFFFF;\">" + text + "</b><br>";
}

inline QString warningBlock() {
  return "<b style=\"font-size:50px; color:#FF2D2D;\">READ EVERY STEP BEFORE YOU START.</b><br><br>" +
         heading("Warning: batteries can explode") +
         "A charging battery gives off hydrogen gas, which can explode from a spark or flame. Battery acid burns skin and eyes.<br>"
         "&bull; Wear eye protection.<br>"
         "&bull; No sparks, flames or smoking near the battery.<br>"
         "&bull; Charge only where there's good airflow.<br>"
         "&bull; Never charge a frozen battery.<br><br>";
}

inline QString disclaimer() {
  return "<span style=\"font-size:36px; color:#9A9A9A;\">This guide is general information, not professional advice. Always follow the "
         "instructions from your battery charger's maker and your vehicle's owner's manual; if they differ from this guide, follow "
         "them. You are responsible for working safely. If you're not sure about any step, have a professional do it.</span>";
}

inline QString chargingGuide() {
  return heading("12V Charging Guide") + "<br>" + warningBlock() +
         mark("<b>Don't plug in your vehicle's high-voltage charger while the 12V charger is charging the battery.</b>") + "<br><br>" +
         "Plugging in your vehicle's high-voltage charger <b>DOES NOT</b> fully charge the 12V accessory battery. "
         "(That's why you need to charge it with a battery charger before any testing takes place.)<br><br>" +
         heading("Steps") +
         "1. Turn the car off and unplug the high-voltage charger.<br><br>"
         "2. Make sure the battery charger is unplugged from the wall and turned off.<br><br>"
         "3. Connect the charger's <b style=\"color:#FF2D2D;\">red</b> clamp to the battery's <b>positive (+)</b> post.<br><br>"
         "4. Connect the charger's <b>black</b> clamp to bare, unpainted metal on the car's frame or engine-bay bracket, "
         "<b>not</b> to the battery's negative (−) post.<br><br>"
         "5. Plug in the charger and turn it on. Set it to your vehicle's battery type. Check the label on the battery; don't guess.<br><br>"
         "6. Let it charge overnight, until the charger shows full or float.<br><br>"
         "7. In the morning, unplug the charger from the wall first. Then remove the black clamp, then the red clamp.<br><br>" +
         mark("8. Only plug the high-voltage charger back in after the 12V charger is "
              "<b style=\"color:#D00000;\">fully disconnected</b>.") + "<br><br>" +
         disclaimer();
}

inline QString loadTestGuide() {
  return heading("Battery Load Test Guide") + "<br>" + warningBlock() +
         heading("Why it can't be tested in the car like a gas car") +
         mark("In an EV, the car's DC-DC converter charges the 12V battery whenever the car is on, including during a test. "
              "That can hide a weak battery, and the test may make the car log faults.") + "<br>"
         "The battery has to come out of the car to be load tested.<br><br>" +
         heading("Step 1: Charge it fully first") +
         "Follow the 12V Charging Guide the night before. A battery that isn't fully charged can fail a load test even when it's fine.<br><br>" +
         heading("Step 2: Remove the battery") +
         "1. Take off rings, watches, and metal jewelry.<br><br>"
         "2. Turn the car off, unplug the high-voltage charger, and close the doors. Wait at least 10 minutes so the car's systems go to sleep.<br><br>"
         "3. " + mark("<b>Disconnect the negative (−) cable first,</b>") + " then the positive (+).<br><br>"
         "4. " + mark("<b>Isolate the cable clamps right away.</b>") + " Wrap each loose clamp, especially the <b>positive (+)</b>, in a thick, "
         "dry rag secured with tape, or several tight wraps of electrical tape. Then tie the cables back so they can't touch each other or "
         "any metal on the car. A clamp that touches the other clamp or the frame can short out, causing sparks, burns, or damage to the "
         "car's electronics.<br><br>"
         "5. Remove the hold-down and lift the battery out, keeping it upright. It's heavy.<br><br>" +
         heading("Step 3: Let it rest") +
         "Let the battery sit indoors at room temperature for 2–3 hours. A cold battery can test weak when it isn't.<br><br>" +
         heading("Step 4: Have it tested out of the car") +
         "Take it to an auto parts store and have it load tested on its own. Bring the ratings from the battery's label. "
         "If the result is \"charge and retest,\" that isn't a fail: charge it fully and test it again.<br><br>" +
         heading("Step 5: Put it back (or install a new one)") +
         "1. Set it in place, upright, and secure the hold-down.<br><br>"
         "2. Unwrap the <b>positive (+)</b> clamp only. " + mark("<b>Connect the positive (+) cable first.</b>") + "<br><br>"
         "3. Then unwrap the <b>negative (−)</b> clamp and " + mark("<b>connect it last.</b>") + " Tighten both clamps snugly.<br><br>"
         "4. Some car settings may reset after the battery has been disconnected. That's normal.<br><br>" +
         heading("If you replace it, charge the new one first") +
         "A new battery may have sat on a store shelf for months. Charge it fully with a battery charger before you install it.<br><br>" +
         heading("Not comfortable doing this yourself?") +
         "An auto parts store or a mechanic can remove, test, and replace the battery for you. There's no shame in it. This is work "
         "where tired hands or one slipped tool causes real damage.<br><br>" +
         heading("Before you buy a replacement") +
         "Your car's 12V battery may be a less common size that many stores don't keep in stock, and in-store prices can run higher. "
         "If you're not in a hurry, compare prices online first. If you're stuck and need it today, the store is fine.<br><br>" +
         disclaimer();
}

inline void show(const QString &html, QWidget *parent) {
  ConfirmationDialog::rich(html, parent);
}

}  // namespace battery_guides
