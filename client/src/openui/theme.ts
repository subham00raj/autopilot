/**
 * OpenUI theme in the style of Claude's inline visuals: warm neutrals that
 * match the app (ink #1a1a1a, hairlines #ebebea), quiet surfaces, no shadows,
 * and a warm, muted chart palette led by clay.
 */
import { createTheme, defaultLightTheme } from "@openuidev/react-ui";

const C = {
  ink: "#1A1A1A",
  ink2: "#4D4D4D",
  muted: "#8A8A8A",
  faint: "#B5B5B5",
  line: "#EBEBEA",
  lineStrong: "#DEDDDA",
  fill: "#F4F4F3",
  panel: "#F9F9F8",
  white: "#FFFFFF",
  hover: "#F0F0EF",

  clay: "#D97757",
  sky: "#6A9BCC",
  sand: "#C9A66B",
  olive: "#7E9461",
  lavender: "#9B87C4",
  brick: "#B5544A",
  stone: "#A3A29C",

  // Status: muted, never shouting.
  infoBg: "#EEF3FA",
  info: "#3B6FA8",
  okBg: "#EDF5EE",
  ok: "#2F7D4F",
  warnBg: "#FBF3E4",
  warn: "#9A6A14",
  badBg: "#FBEDEB",
  bad: "#B5443A",
};

const FONT = '"Inter Variable", system-ui, -apple-system, "Segoe UI", sans-serif';

/** OpenUI's text tokens name a font ("Inter") the app doesn't load. */
const fonts = Object.fromEntries(
  Object.entries(defaultLightTheme)
    .filter((entry): entry is [string, string] => typeof entry[1] === "string" && entry[1].includes('"Inter"'))
    .map(([key, value]) => [key, value.replace(/"Inter",\s*sans-serif/g, FONT)]),
);

/** OpenUI charts take the N colours around the middle of the palette rather
 *  than the first N, so it is arranged around clay: 1 series → clay;
 *  2 → sky, sand; 3 → sky, clay, sand; 4 → + lavender; 5 → + olive;
 *  6 → + stone; 7 → + brick. */
const CHART = [C.brick, C.olive, C.sky, C.clay, C.sand, C.lavender, C.stone];

export const chatTheme = createTheme({
  ...fonts,

  background: C.white,
  foreground: C.white,
  popoverBackground: C.white,
  sunkLight: C.panel,
  sunk: C.panel,
  sunkDeep: C.fill,
  elevatedLight: C.panel,
  elevated: C.fill,
  elevatedStrong: C.line,
  elevatedIntense: C.faint,
  highlightSubtle: C.panel,
  highlight: C.hover,
  highlightStrong: C.fill,
  highlightIntense: C.lineStrong,
  invertedBackground: C.ink,
  overlay: "rgba(20, 20, 19, 0.4)",

  textNeutralPrimary: C.ink,
  textNeutralSecondary: C.muted,
  textNeutralTertiary: C.faint,
  textNeutralLink: C.ink,
  textBrand: C.clay,
  textAccentPrimary: C.white,
  textAccentSecondary: "rgba(255, 255, 255, 0.7)",
  textAccentTertiary: "rgba(255, 255, 255, 0.4)",

  interactiveAccentDefault: C.ink,
  interactiveAccentHover: "#333333",
  interactiveAccentPressed: "#000000",
  interactiveAccentDisabled: C.lineStrong,

  borderDefault: C.line,
  borderInteractive: C.lineStrong,
  borderInteractiveEmphasis: C.faint,
  borderInteractiveSelected: C.ink,
  borderAccent: C.line,
  borderAccentEmphasis: C.ink,
  borderAccentSelected: C.ink,

  infoBackground: C.infoBg,
  textInfoPrimary: C.info,
  textInfoInverted: C.infoBg,
  borderInfo: C.infoBg,
  borderInfoEmphasis: C.info,
  successBackground: C.okBg,
  textSuccessPrimary: C.ok,
  textSuccessInverted: C.okBg,
  borderSuccess: C.okBg,
  borderSuccessEmphasis: C.ok,
  alertBackground: C.warnBg,
  textAlertPrimary: C.warn,
  textAlertInverted: C.warnBg,
  borderAlert: C.warnBg,
  borderAlertEmphasis: C.warn,
  dangerBackground: C.badBg,
  textDangerPrimary: C.bad,
  textDangerSecondary: C.bad,
  textDangerTertiary: "#E3A39C",
  borderDanger: C.badBg,
  borderDangerEmphasis: C.bad,
  interactiveDestructiveAccentDefault: C.bad,
  interactiveDestructiveAccentHover: "#9C3A31",
  interactiveDestructiveAccentPressed: "#9C3A31",

  shadowS: "none",
  shadowM: "none",
  shadowL: "none",
  shadowXl: "0 4px 16px rgba(20, 20, 19, 0.10)",

  radiusS: "6px",
  radiusM: "8px",
  radiusL: "10px",
  radiusXl: "12px",
  radius2xl: "12px",

  defaultChartPalette: CHART,
});
