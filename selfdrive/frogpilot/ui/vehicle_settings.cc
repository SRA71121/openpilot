#include <QDir>
#include <QRegularExpression>
#include <QTextStream>

#include "selfdrive/frogpilot/ui/vehicle_settings.h"

#include <QJsonArray>
#include <QJsonDocument>
#include "selfdrive/frogpilot/ui/battery_guides.h"

QStringList getCarNames(const QString &carMake) {
  QMap<QString, QString> makeMap;
  makeMap["acura"] = "honda";
  makeMap["audi"] = "volkswagen";
  makeMap["buick"] = "gm";
  makeMap["cadillac"] = "gm";
  makeMap["chevrolet"] = "gm";
  makeMap["chrysler"] = "chrysler";
  makeMap["dodge"] = "chrysler";
  makeMap["ford"] = "ford";
  makeMap["gm"] = "gm";
  makeMap["gmc"] = "gm";
  makeMap["genesis"] = "hyundai";
  makeMap["honda"] = "honda";
  makeMap["hyundai"] = "hyundai";
  makeMap["infiniti"] = "nissan";
  makeMap["jeep"] = "chrysler";
  makeMap["kia"] = "hyundai";
  makeMap["lexus"] = "toyota";
  makeMap["lincoln"] = "ford";
  makeMap["man"] = "volkswagen";
  makeMap["mazda"] = "mazda";
  makeMap["nissan"] = "nissan";
  makeMap["ram"] = "chrysler";
  makeMap["seat"] = "volkswagen";
  makeMap["subaru"] = "subaru";
  makeMap["tesla"] = "tesla";
  makeMap["toyota"] = "toyota";
  makeMap["volkswagen"] = "volkswagen";
  makeMap["skoda"] = "volkswagen";

  QString dirPath = "../../selfdrive/car";
  QDir dir(dirPath);
  QString targetFolder = makeMap.value(carMake, carMake);
  QStringList names;

  foreach (const QString &folder, dir.entryList(QDir::Dirs | QDir::NoDotAndDotDot)) {
    if (folder == targetFolder) {
      QFile file(dirPath + "/" + folder + "/values.py");
      if (file.open(QIODevice::ReadOnly | QIODevice::Text)) {
        QRegularExpression regex("class CAR\\(StrEnum\\):([\\s\\S]*?)(?=^\\w)", QRegularExpression::MultilineOption);
        QRegularExpressionMatch match = regex.match(QTextStream(&file).readAll());
        file.close();

        if (match.hasMatch()) {
          QRegularExpression nameRegex("=\\s*\"([^\"]+)\"");
          QRegularExpressionMatchIterator it = nameRegex.globalMatch(match.captured(1));
          while (it.hasNext()) {
            names << it.next().captured(1);
          }
        }
      }
    }
  }

  std::sort(names.begin(), names.end());
  return names;
}

// Smart Eco fork (Dec 19): settings read only when the car starts (part of the car's setup). Changing one while the
// car is on: say so once per session - it's the CAR that needs restarting, not the comma.
static void showCarRestartNote(QWidget *parent) {
  static bool shown = false;
  if (shown) {
    return;
  }
  shown = true;
  FrogPilotConfirmationDialog::toggleAlert("Restart the car for this to take effect.\n\nTurn the car off and back on. Until then it keeps using the old value.", "OK", parent);
}

FrogPilotVehiclesPanel::FrogPilotVehiclesPanel(SettingsWindow *parent) : FrogPilotListWidget(parent) {
  selectMakeButton = new ButtonControl(tr("Select Make"), tr("SELECT"));
  QObject::connect(selectMakeButton, &ButtonControl::clicked, [this]() {
    QStringList makes = {
      "Acura", "Audi", "BMW", "Buick", "Cadillac", "Chevrolet", "Chrysler", "Dodge", "Ford", "GM", "GMC",
      "Genesis", "Honda", "Hyundai", "Infiniti", "Jeep", "Kia", "Lexus", "Lincoln", "MAN", "Mazda",
      "Mercedes", "Nissan", "Ram", "SEAT", "Subaru", "Tesla", "Toyota", "Volkswagen", "Volvo", "Škoda",
    };

    QString newMakeSelection = MultiOptionDialog::getSelection(tr("Select a Make"), makes, "", this);
    if (!newMakeSelection.isEmpty()) {
      carMake = newMakeSelection;
      params.putNonBlocking("CarMake", carMake.toStdString());
      selectMakeButton->setValue(newMakeSelection);
      setModels();
    }
  });
  addItem(selectMakeButton);

  selectModelButton = new ButtonControl(tr("Select Model"), tr("SELECT"));
  QString modelSelection = QString::fromStdString(params.get("CarModel"));
  QObject::connect(selectModelButton, &ButtonControl::clicked, [this]() {
    QString newModelSelection = MultiOptionDialog::getSelection(tr("Select a Model"), models, "", this);
    if (!newModelSelection.isEmpty()) {
      params.putNonBlocking("CarModel", newModelSelection.toStdString());
      selectModelButton->setValue(newModelSelection);
    }
  });
  selectModelButton->setValue(modelSelection);
  addItem(selectModelButton);
  selectModelButton->setVisible(false);

  ParamControl *forceFingerprint = new ParamControl("ForceFingerprint", "Disable Automatic Fingerprint Detection", "Forces the selected fingerprint and prevents it from ever changing.", "", this);
  addItem(forceFingerprint);

  // Smart Eco fork: read-only trouble code scan, run at the next car start
  readCodesButton = new ButtonControl(tr("Read Trouble Codes"), tr("READ"),
    tr("Asks the car's modules for stored trouble codes the next time you turn the car on. Read-only: codes are never cleared, "
       "and it runs before openpilot is ready, adding a few seconds to startup that one time."));
  QObject::connect(readCodesButton, &ButtonControl::clicked, [this]() {
    params.putBool("CarCodesRequest", true);
    readCodesButton->setValue(tr("At next start"));
    ConfirmationDialog::alert(tr("Trouble codes will be read the next time you turn the car on. Results show under "
                                 "'Last Trouble Code Scan' and on the Car Tools page in Fleet Manager."), this);
  });
  addItem(readCodesButton);

  lastCodesButton = new ButtonControl(tr("Last Trouble Code Scan"), tr("VIEW"), "");
  QObject::connect(lastCodesButton, &ButtonControl::clicked, [this]() {
    // Smart Eco fork: the full list, scrollable, with Send to Phone (the report is built by phone_notifyd)
    QString report = QString::fromStdString(params.get("CarCodesReport"));
    if (report.isEmpty()) {
      QString summary = QString::fromStdString(params.get("CarCodesSummary"));
      ConfirmationDialog::alert(summary.isEmpty() ? tr("No scan yet. Tap READ, then turn the car on.") : summary, this);
      return;
    }
    QString html = report.toHtmlEscaped();
    html.replace("\n  ", "\n&nbsp;&nbsp;&nbsp;&nbsp;").replace("\n", "<br>");
    battery_guides::showSendable(html, "codes", this);
  });
  addItem(lastCodesButton);

  // Smart Eco fork: one-tap test, does the car give up its battery charge level and capacity (pack_test.py)
  ButtonControl *packTestButton = new ButtonControl(tr("Battery Charge Test"), tr("TEST"),
    tr("Asks the car for its big battery's charge level and capacity the next time you turn the car on. It only reads, and it "
       "runs before openpilot is ready, adding a few seconds to startup that one time."));
  QObject::connect(packTestButton, &ButtonControl::clicked, [this]() {
    params.putBool("PackTestRequest", true);
    ConfirmationDialog::alert(tr("The test runs the next time you turn the car on. See 'Last Battery Charge Test' after that."), this);
  });
  addItem(packTestButton);

  ButtonControl *lastPackTestButton = new ButtonControl(tr("Last Battery Charge Test"), tr("VIEW"), "");
  QObject::connect(lastPackTestButton, &ButtonControl::clicked, [this]() {
    QString report = QString::fromStdString(params.get("PackTestReport"));
    if (params.getBool("PackTestRequest")) {
      report = tr("The test hasn't run yet. Turn the car off, then back on.");
    } else if (report.isEmpty()) {
      report = tr("No test yet. Tap TEST, then turn the car off and back on.");
    }
    ConfirmationDialog::rich(report.toHtmlEscaped().replace("\n", "<br>"), this);
  });
  addItem(lastPackTestButton);

  // Smart Eco fork: one-minute parked test, can the comma keep hearing the OBD2 port in driving mode (listen_test.py)
  ButtonControl *listenTestButton = new ButtonControl(tr("Listening Test"), tr("START"),
    tr("Listens to the car's OBD2 port for one minute while parked, to see if the tire pressures and big battery can be read the "
       "whole time the car is on. It only listens and never sends anything."));
  QObject::connect(listenTestButton, &ButtonControl::clicked, [this]() {
    if (!started) {
      ConfirmationDialog::alert(tr("Turn the car on, leave it in Park, then tap START."), this);
      return;
    }
    paramsMemory.putBool("ListenTestRequest", true);
    ConfirmationDialog::alert(tr("Listening for one minute. Leave the car on and in Park, then see 'Last Listening Test'."), this);
  });
  addItem(listenTestButton);

  ButtonControl *lastListenTestButton = new ButtonControl(tr("Last Listening Test"), tr("VIEW"), "");
  QObject::connect(lastListenTestButton, &ButtonControl::clicked, [this]() {
    QString report = QString::fromStdString(params.get("ListenTestReport"));
    if (paramsMemory.getBool("ListenTestRequest")) {
      report = started ? tr("Still listening. Give it about a minute, with the car in Park.") : tr("The car turned off before the test finished. Turn it on and tap START again.");
    } else if (report.isEmpty()) {
      report = tr("No test yet. With the car on and in Park, tap START.");
    }
    ConfirmationDialog::rich(report.toHtmlEscaped().replace("\n", "<br>"), this);
  });
  addItem(lastListenTestButton);

  // Smart Eco fork: Passing Boost event notes (kept on the comma only; newest first)
  ButtonControl *passingEventsButton = new ButtonControl(tr("Passing Events"), tr("VIEW"),
    tr("Notes saved when a car you were passing sped up alongside you during Passing Boost: when and where, speeds before "
       "and during the pass, and when you pressed the accelerator. The drive is bookmarked each time so the footage is kept. "
       "Stays on the comma."));
  QObject::connect(passingEventsButton, &ButtonControl::clicked, [this]() {
    QJsonArray events = QJsonDocument::fromJson(QByteArray::fromStdString(params.get("PassingEvents"))).array();
    if (events.isEmpty()) {
      ConfirmationDialog::alert(tr("No passing events recorded."), this);
      return;
    }
    QStringList blocks;
    for (const QJsonValue &v : events) {
      blocks << v.toString().toHtmlEscaped().replace("\n", "<br>");
    }
    ConfirmationDialog dlg(blocks.join("<br><br><hr><br>"), tr("Clear List"), tr("Close"), true, this);
    if (dlg.exec() && ConfirmationDialog::confirm(tr("Delete all saved passing event notes? Bookmarked footage is not affected."), tr("Delete"), this)) {
      params.remove("PassingEvents");
    }
  });
  addItem(passingEventsButton);

  std::vector<std::tuple<QString, QString, QString, QString>> vehicleToggles {
    {"EVTable", "EV Lookup Tables", "Smoothen out the gas and brake controls for EV vehicles.", ""},
    {"GasRegenCmd", "GM Truck Gas Tune", "Increase acceleration and smoothen brake to stop. For use on Silverado/Sierra only.", ""},
    {"LongPitch", "Long Pitch Compensation", "Reduce speed and acceleration error for greater passenger comfort and improved vehicle efficiency.", ""},
    {"LowerVolt", "Lower Volt Enable Speed", "Lower the Volt's minimum enable speed to enable openpilot at any speed.", ""},
    {"BoltEV", "Bolt EV (Hatchback)", "Turn on if your car is a 2022-23 Chevy Bolt EV, not the longer Bolt EUV. Uses the EV's real wheelbase (2.60 m) and weight for the steering math. Both models share the same openpilot support.", ""},

    {"CrosstrekTorque", "Subaru Crosstrek Torque Increase", "Increases the maximum allowed torque for the Subaru Crosstrek.", ""},

    {"LockDoors", "Lock Doors In Drive", "Automatically lock the doors when in drive and unlock when in park.", ""},
    {"LongitudinalTune", "Longitudinal Tune", "Use a custom Toyota longitudinal tune.\n\nCydia = More focused on TSS-P vehicles but works for all Toyotas\n\nDragonPilot = Focused on TSS2 vehicles\n\nFrogPilot = Takes the best of both worlds with some personal tweaks focused around my 2019 Lexus ES 350", ""},
    {"SNGHack", "Stop and Go Hack", "Enable the 'Stop and Go' hack for vehicles without stock stop and go functionality.", ""},
  };

  for (const auto &[param, title, desc, icon] : vehicleToggles) {
    ParamControl *toggle;

    if (param == "LongitudinalTune") {
      std::vector<std::pair<QString, QString>> tuneOptions{
        {"StockTune", tr("Stock")},
        {"CydiaTune", tr("Cydia's")},
        {"DragonPilotTune", tr("DragonPilot's")},
        {"FrogsGoMooTune", tr("FrogPilot's")},
      };
      toggle = new FrogPilotButtonsParamControl(param, title, desc, icon, tuneOptions);

      QObject::connect(static_cast<FrogPilotButtonsParamControl*>(toggle), &FrogPilotButtonsParamControl::buttonClicked, [this]() {
        if (started) {
          if (FrogPilotConfirmationDialog::toggle("Reboot required to take effect.", "Reboot Now", this)) {
            Hardware::reboot();
          }
        }
      });

    } else {
      toggle = new ParamControl(param, title, desc, icon, this);
    }

    toggle->setVisible(false);
    addItem(toggle);
    toggles[param.toStdString()] = toggle;

    QObject::connect(toggle, &ToggleControl::toggleFlipped, [this]() {
      updateToggles();
    });

    QObject::connect(toggle, &AbstractControl::showDescriptionEvent, [this]() {
      update();
    });
  }

  // Smart Eco fork: BoltEV is part of the car's setup - the car needs restarting, not the comma
  QObject::connect(toggles["BoltEV"], &ToggleControl::toggleFlipped, [this]() {
    if (started) {
      showCarRestartNote(this);
    }
  });

  std::set<std::string> rebootKeys = {"CrosstrekTorque", "GasRegenCmd", "LowerVolt"};
  for (const std::string &key : rebootKeys) {
    QObject::connect(toggles[key], &ToggleControl::toggleFlipped, [this]() {
      if (started) {
        if (FrogPilotConfirmationDialog::toggle("Reboot required to take effect.", "Reboot Now", this)) {
          Hardware::reboot();
        }
      }
    });
  }

  QObject::connect(uiState(), &UIState::offroadTransition, this, [this](bool offroad) {
    if (!offroad) {
      std::thread([this]() {
        while (carMake.isEmpty()) {
          std::this_thread::sleep_for(std::chrono::seconds(1));
          carMake = QString::fromStdString(params.get("CarMake"));
        }
        setModels();
      }).detach();
    }
  });

  QObject::connect(uiState(), &UIState::uiUpdate, this, &FrogPilotVehiclesPanel::updateState);

  carMake = QString::fromStdString(params.get("CarMake"));
  if (!carMake.isEmpty()) {
    setModels();
  }
}

void FrogPilotVehiclesPanel::updateState(const UIState &s) {
  started = s.scene.started;
}

void FrogPilotVehiclesPanel::updateToggles() {
  std::thread([this]() {
    paramsMemory.putBool("FrogPilotTogglesUpdated", true);
    std::this_thread::sleep_for(std::chrono::seconds(1));
    paramsMemory.putBool("FrogPilotTogglesUpdated", false);
  }).detach();
}

void FrogPilotVehiclesPanel::setModels() {
  models = getCarNames(carMake.toLower());
  setToggles();
}

void FrogPilotVehiclesPanel::setToggles() {
  selectMakeButton->setValue(carMake);
  selectModelButton->setVisible(!carMake.isEmpty());

  bool gm = carMake == "Buick" || carMake == "Cadillac" || carMake == "Chevrolet" || carMake == "GM" || carMake == "GMC";
  bool subaru = carMake == "Subaru";
  bool toyota = carMake == "Lexus" || carMake == "Toyota";

  for (auto &[key, toggle] : toggles) {
    if (toggle) {
      toggle->setVisible(false);

      if (gm) {
        toggle->setVisible(gmKeys.find(key.c_str()) != gmKeys.end());
      } else if (subaru) {
        toggle->setVisible(subaruKeys.find(key.c_str()) != subaruKeys.end());
      } else if (toyota) {
        toggle->setVisible(toyotaKeys.find(key.c_str()) != toyotaKeys.end());
      }
    }
  }

  update();
}
