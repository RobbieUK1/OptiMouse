import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons as Commons
import qs.Ui

// Opens OptiMouse, and switches the pointer style on right-click. Shown or
// hidden by "Show in the top bar" in the app, through its settings file.
BarWidget {
  id: root
  moduleName: "io.github.robbieuk1.optimouse"

  readonly property string app: decodeURIComponent(
    String(Qt.resolvedUrl("optimouse.py")).replace(/^file:\/\//, ""))
  property bool shown: true
  property string pointerStyle: "outline"
  property bool showAppIcon: false
  property string appIcon: "gilded"

  visible: root.shown
  implicitWidth: root.shown ? button.implicitWidth : 0
  implicitHeight: root.shown ? button.implicitHeight : 0

  function applySettings(raw) {
    var settings
    try {
      settings = JSON.parse(raw)
    } catch (error) {
      return
    }
    root.shown = settings.bar_widget !== false
    root.pointerStyle = settings.style === "filled" ? "filled" : "outline"
    root.showAppIcon = settings.bar_app_icon === true
    root.appIcon = ["gilded", "mint", "kinetic"].indexOf(settings.icon) >= 0 ? settings.icon : "gilded"
  }

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  FileView {
    path: Quickshell.env("HOME") + "/.config/optimouse/settings.json"
    watchChanges: true
    printErrors: false
    onLoaded: root.applySettings(text())
    onFileChanged: reload()
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.pointerStyle === "filled" ? "󰇀" : "󰆿"
    labelVisible: !root.showAppIcon
    fixedWidth: root.vertical ? -1 : Commons.Style.bar.iconSlot
    fixedHeight: root.vertical ? Commons.Style.bar.iconSlot : -1
    tooltipText: strings.t("tooltip." + root.pointerStyle)
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton)
        Quickshell.execDetached([root.app, "--toggle-style"])
      else
        Quickshell.execDetached(["omarchy-launch-or-focus", "io\\.github\\.robbieuk1\\.optimouse", "--", "uwsm-app", "--", root.app])
    }

    Image {
      visible: root.showAppIcon
      anchors.centerIn: parent
      width: Commons.Style.bar.iconCanvas
      height: width
      scale: button.pressScale
      source: root.showAppIcon ? Qt.resolvedUrl("icons/" + root.appIcon + ".png") : ""
      sourceSize: Qt.size(128, 128)
      mipmap: true
    }
  }
}
