.pragma library

var bg = "#0e1118"
var sidebar = "#131722"
var panel = "#171c29"
var panel2 = "#1e2435"
var panel3 = "#252c41"
var border = "#2a3247"
var borderLight = "#3a4560"
var text = "#e9edf6"
var muted = "#8d99b3"
var dim = "#66718a"
var accent = "#ff7a45"
var accentHover = "#ff9166"
var accentPressed = "#e86633"
var accentSoft = "#2b1d18"
var success = "#45d483"
var successSoft = "#122b22"
var warning = "#f6c453"
var warningSoft = "#2c2614"
var error = "#f87171"
var errorSoft = "#2e1a1d"
var info = "#65a9ff"
var infoSoft = "#16243a"

function sourceColor(source) {
    if (source === "env") return warning
    if (source === "keyring") return success
    if (source === "vault") return info
    return error
}

function sourceLabel(source) {
    if (source === "env") return "MISTRAL_API_KEY"
    if (source === "keyring") return "Системный keyring"
    if (source === "vault") return "Зашифрованное хранилище"
    return "Ключ не найден"
}
