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

  readonly property string app: Quickshell.env("HOME") + "/.local/share/optimouse/optimouse.py"
  property bool shown: true
  property string pointerStyle: "outline"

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
    tooltipText: strings.t("tooltip." + root.pointerStyle)
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton)
        Quickshell.execDetached([root.app, "--toggle-style"])
      else
        Quickshell.execDetached(["omarchy-launch-or-focus", "optimouse\\.py", "--", "uwsm-app", "--", root.app])
    }
  }
}
