/** Color de letra por equipo (legible sobre fondo oscuro). */
export const TEAM_COLOR: Record<string, string> = {
  ATL: "#E8484C", BOS: "#22B86A", BKN: "#F2F2F2", CHA: "#1FB5C9", CHI: "#E0284F", CLE: "#C2405E",
  DAL: "#3B8EE8", DEN: "#FEC524", DET: "#2F7FDF", GSW: "#FFC72C", HOU: "#E0284F", IND: "#FDBB30",
  LAC: "#3A7BE0", LAL: "#FDB927", MEM: "#7D9BD6", MIA: "#E0324F", MIL: "#2FA862", MIN: "#3E8EDE",
  NOP: "#C9AE6E", NYK: "#F58426", OKC: "#2496DD", ORL: "#1E8FDB", PHI: "#3D86E0", PHX: "#F06A2E",
  POR: "#E8484C", SAC: "#9B7FDB", SAS: "#C4CED4", TOR: "#E0284F", UTA: "#9B7FDB", WAS: "#E8384F",
};
export const teamColor = (t: string) => TEAM_COLOR[t] ?? "#cbd5e1";
