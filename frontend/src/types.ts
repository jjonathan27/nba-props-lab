export type Side = "OVER" | "UNDER";
export type Risk = "BAJO" | "MEDIO" | "ALTO";
export type Tier = "ÉLITE" | "SÓLIDO" | "JUSTO";

export interface RiskItem { label: string; w: number; sev: "alta" | "media" | "baja" }

export interface Pick {
  id: string; player_id: number; player: string; position: string; team: string; opp: string;
  home: boolean; market: string; market_label: string; side: Side; line: number;
  line_source: "mercado" | "estimada"; est_line: number; book: string | null; n_books: number;
  odds_dec: number; odds_am: number; implied: number | null; implied_novig: number | null;
  proj: number; sd: number; discrete: boolean; edge: number; edge_pct: number;
  p_model: number; p_push: number; ev: number; ev_real: boolean;
  hit_l5: string; hit_l10: string; hit_l10_pct: number; hit_season: string; h2h: string;
  l5: number | null; l10: number | null; season_avg: number | null; min_l5: number | null; min_s: number | null;
  conf: number; tier: Tier; risk: Risk; risk_score: number; risks: RiskItem[]; reasons: string[];
  trap: boolean; status: string; status_comment: string;
  vacancy: { outs: string[]; boost_pct: number };
  factors: Record<string, number>; details: [string, string][];
  b2b: boolean; three_in_four: boolean; opp_b2b: boolean; spread_team: number | null; total: number | null;
  p_stats: number; p_market: number | null; n_market: number; consistency: number; consistent: boolean;
  floor_pick: boolean; minutes_safe: boolean; inflated: boolean; normal_level: number | null; vac_evidence: boolean;
  casino: ("libros" | "racha")[];
  casino_detail: { kind: string; label: string; move: number | null; open_line: number | null; dec: number | null }[];
  rank_score: number; irregular: boolean; venue_hit: number; venue_n: number; role_regress: boolean;
  form: TeamForm | null; opp_form: TeamForm | null; start_utc: string | null;
}

export interface TeamForm { w: number; l: number; net: number; streak: string }

export interface GameLog {
  game_date: string; opp: string; home: number; min: number; fga: number; fg3a: number;
  pts: number; reb: number; ast: number; fg3m: number; pra: number; pr: number; pa: number; ra: number;
}

export interface PlayerPayload {
  name: string; team: string; opp: string; position: string; games: GameLog[]; h2h: GameLog[];
  outs: string[]; b2b: boolean; three_in_four: boolean; home: boolean;
  form: TeamForm | null; opp_form: TeamForm | null;
}

export interface TeamProfile {
  pace: number; pace_l10: number; pace_rank: number; pace_l10_rank: number; def_rtg: number; def_rtg_rank: number;
  net_rtg: number; net_rtg_rank: number; reb_allowed: number; reb_allowed_rank: number;
  oreb_allowed: number; oreb_allowed_rank: number; dreb_allowed: number; dreb_allowed_rank: number;
  fg3m_allowed: number; fg3m_allowed_rank: number; pts_allowed: number; pts_allowed_rank: number;
  ast_allowed: number; ast_allowed_rank: number; fta_allowed: number; fta_allowed_rank: number; sample: string;
}

export interface OutPlayer { player_id: number; name: string; status: string; min: number; fga: number }

export interface Game {
  game_id: string; home: string; away: string; start_utc: string; status: string;
  spread_home: number | null; total: number | null; pace_combined: number | null;
  home_profile: TeamProfile | null; away_profile: TeamProfile | null;
  home_fatigue: { b2b: boolean; three_in_four: boolean }; away_fatigue: { b2b: boolean; three_in_four: boolean };
  home_outs: OutPlayer[]; away_outs: OutPlayer[];
}

export interface Injury { team: string; player_name: string; status: string; comment: string; source: string }

export interface DayData {
  date: string; generated_at: string;
  summary: {
    games: number; injury_source: string | null; injury_updated: string | null; picks: number;
    lines_real: number; lines_estimated: number; games_pending: number; injury_pdf?: string | null; lines_sources: string[]; history_updated: string | null;
    history_games: number;
  };
  games: Game[]; injuries: Injury[]; picks: Pick[]; players: Record<string, PlayerPayload>;
  markets: Record<string, string>;
}

export interface Status {
  today: string; now: string; history_updated: string | null; history_job: any; lines_job: any;
  keys: { sgo: boolean; oddsapi: boolean; espn_props: boolean };
  odds_api_remaining: string | null; markets: string[];
  autopilot: { at: string; done?: string[]; error?: string } | null; lines_today: number; demo: boolean; history_last: string | null;
}

export const MARKET_COL: Record<string, keyof GameLog> = {
  PTS: "pts", REB: "reb", AST: "ast", "3PM": "fg3m", PRA: "pra", PR: "pr", PA: "pa", RA: "ra",
};
