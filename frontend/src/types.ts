export type Side = "OVER" | "UNDER";
export type Risk = "BAJO" | "MEDIO" | "ALTO";
export type Tier = "ÉLITE" | "SÓLIDO" | "JUSTO";
export type TrackMode = "derecha" | "parlay_baja";

export interface RiskItem { label: string; w: number; sev: "alta" | "media" | "baja" }

export interface SimCurvePoint {
  line: number;
  p_over: number;
  p_under: number;
  fair_over_dec: number;
  fair_under_dec: number;
}

export interface ParlayAlt {
  line: number;
  odds_dec: number;
  odds_am: number;
  fair_odds_dec: number;
  fair_odds_am: number;
  book: string;
  p_model: number;
  implied: number;
  prob_edge_pts: number;
  parlay_score: number;
  is_real_alt: boolean;
  emp_p20: number;
  hit_l5: string;
  hit_l10: string;
  hit_l10_pct: number;
  hit_season: string;
  hit_season_pct: number;
}

export interface PmRef {
  source: string;
  line: number;
  p_over: number;
  fair_over_dec: number;
  fair_under_dec: number;
  title?: string;
}

export interface PmGame {
  source: string;
  team_probs: Record<string, number>;
  total?: number;
  total_over_prob?: number;
  title?: string;
}

export interface RefCrew {
  officials: string[];
  known: number;
  fouls_pg: number;
  fta_pg: number;
  over_pct: number;
  foul_factor: number;
  total_factor: number;
  strict: boolean;
  label: string;
}

export interface TeamForm { w: number; l: number; net: number; streak: string }

export interface TeamVenueSlice {
  gp: number;
  w: number;
  l: number;
  net: number;
  pace: number | null;
  pts_for: number;
  pts_against: number;
  streak?: string;
}

export interface TeamVenueForm {
  overall: TeamVenueSlice | null;
  home_l10: TeamVenueSlice | null;
  home_season: TeamVenueSlice | null;
  away_l10: TeamVenueSlice | null;
  away_season: TeamVenueSlice | null;
}

export interface TeamH2H {
  n: number;
  wins: number;
  losses: number;
  avg_diff: number | null;
  avg_total: number | null;
  avg_pace: number | null;
  recent: { date: string; home: boolean; pts: number; opp_pts: number; total: number; diff: number; pace: number }[];
}

export interface TeamStanding {
  team: string;
  conf: string;
  wins: number;
  losses: number;
  gp: number;
  win_pct: number;
  net_rtg: number;
  conf_rank: number;
  league_rank: number;
  gb: number;
  gb_playin: number;
}

export interface GameImportance {
  level: string;
  label: string;
  rest_risk: Record<string, boolean>;
}

export interface TechBreakdown {
  shooting_volume: {
    fga_l5: number | null; fga_s: number | null;
    fg3a_l5: number | null; fg3a_s: number | null;
    fta_l5: number | null; fta_s: number | null;
    min_l5: number | null; min_l10: number | null; min_s: number | null;
    min_cv: number;
  };
  form: {
    l5: number | null; l10: number | null; season: number | null;
    team_form: TeamForm | null; opp_form: TeamForm | null;
    team_venue: TeamVenueSlice | null; team_venue_l10: TeamVenueSlice | null;
    opp_venue: TeamVenueSlice | null; opp_venue_l10: TeamVenueSlice | null;
  };
  h2h: {
    player_n: number; player_mean: number | null; player_hits: string;
    team_h2h: TeamH2H | null;
  };
  pace: {
    opp_pace: number | null; opp_pace_l10: number | null;
    opp_pace_rank: number; game_pace: number | null;
  };
  rebounds_allowed: {
    reb: number | null; reb_rank: number;
    oreb: number | null; oreb_rank: number;
    dreb: number | null; dreb_rank: number;
  };
  top_risks: RiskItem[];
}

export interface Pick {
  id: string; player_id: number; player: string; position: string; team: string; opp: string;
  home: boolean; market: string; market_label: string; side: Side; line: number;
  line_source: "mercado" | "estimada"; est_line: number; book: string | null; n_books: number;
  odds_dec: number; odds_am: number; fair_odds_dec: number; fair_odds_am: number;
  implied: number | null; implied_novig: number | null;
  proj: number; sd: number; discrete: boolean; edge: number; edge_pct: number;
  sim_p15: number; sim_p20: number; sim_p50: number; sim_p80: number;
  sim_prob: number; sim_n: number; blowout_pct: number; foul_trouble_pct: number;
  sim_curve: SimCurvePoint[];
  p_model: number; p_push: number; ev: number; ev_real: boolean;
  hit_l5: string; hit_l10: string; hit_l10_pct: number; hit_season: string; h2h: string;
  l5: number | null; l10: number | null; season_avg: number | null; min_l5: number | null; min_s: number | null;
  conf: number; tier: Tier; risk: Risk; risk_score: number; risks: RiskItem[]; reasons: string[];
  trap: boolean; status: string; status_comment: string;
  vacancy: { outs: string[]; boost_pct: number };
  factors: Record<string, number>; details: [string, string][]; tech_breakdown: TechBreakdown;
  b2b: boolean; three_in_four: boolean; opp_b2b: boolean;
  road_trip_len: number; long_road_trip: boolean; altitude: boolean; altitude_venue: string | null;
  spread_team: number | null; total: number | null;
  p_stats: number; p_market: number | null; n_market: number; pm_ref: PmRef | null;
  consistency: number; consistent: boolean;
  floor_pick: boolean; minutes_safe: boolean; inflated: boolean; normal_level: number | null; vac_evidence: boolean;
  rank_score: number; irregular: boolean; venue_hit: number; venue_n: number; role_regress: boolean;
  form: TeamForm | null; opp_form: TeamForm | null;
  venue_form: TeamVenueForm | null; opp_venue_form: TeamVenueForm | null;
  team_h2h: TeamH2H | null; standings: TeamStanding | null; opp_standings: TeamStanding | null;
  importance: GameImportance | null; referees: RefCrew | null;
  parlay_alt: ParlayAlt | null;
  start_utc: string | null;
}

export interface ParlayPick {
  id: string; parent_id: string; mode: "parlay_baja";
  player_id: number; player: string; position: string; team: string; opp: string; home: boolean;
  market: string; market_label: string; side: "OVER";
  line: number; std_line: number; line_source: "mercado" | "estimada";
  parent_line_source: "mercado" | "estimada"; is_real_alt: boolean; book: string;
  odds_dec: number; odds_am: number; fair_odds_dec: number; fair_odds_am: number;
  p_model: number; implied: number; prob_edge_pts: number; parlay_score: number;
  proj: number; sd: number; discrete: boolean;
  sim_p15: number; sim_p20: number; sim_p50: number; sim_p80: number; emp_p20: number;
  sim_n: number; sim_curve: SimCurvePoint[];
  hit_l5: string; hit_l10: string; hit_l10_pct: number; hit_season: string; hit_season_pct: number;
  h2h: string; l5: number | null; l10: number | null; season_avg: number | null;
  min_l5: number | null; min_s: number | null; min_cv: number;
  tier: Tier; risk: Risk; irregular: boolean; status: string; status_comment: string;
  top_risk: string; risks: RiskItem[]; reasons: string[]; details: [string, string][];
  tech_breakdown: TechBreakdown;
  blowout_pct: number; foul_trouble_pct: number;
  b2b: boolean; long_road_trip: boolean; altitude: boolean;
  start_utc: string | null; pm_ref: PmRef | null; referees: RefCrew | null;
  standings: TeamStanding | null; importance: GameImportance | null;
  team_h2h: TeamH2H | null; venue_form: TeamVenueForm | null; opp_venue_form: TeamVenueForm | null;
  form: TeamForm | null; opp_form: TeamForm | null; spread_team: number | null; total: number | null;
  parlay_alt: ParlayAlt;
}

export interface SafeParlayLeg {
  id: string; player_id: number; player: string; team: string; opp: string; home: boolean;
  market: string; market_label: string; line: number; std_line: number;
  odds_dec: number; odds_am: number; p_model: number; implied: number;
  parlay_score: number; is_real_alt: boolean; top_risk: string; parent_id: string;
}

export interface SafeParlay {
  legs: SafeParlayLeg[];
  combined_dec: number;
  combined_am: number;
  joint_prob: number;
  implied_joint_prob: number;
  ev_pct: number;
}

export interface GameLog {
  game_date: string; opp: string; home: number; min: number; fga: number; fg3a: number; fta?: number;
  pts: number; reb: number; ast: number; fg3m: number; pra: number; pr: number; pa: number; ra: number;
}

export interface PlayerPayload {
  name: string; team: string; opp: string; position: string; games: GameLog[]; h2h: GameLog[];
  outs: string[]; b2b: boolean; three_in_four: boolean; home: boolean;
  road_trip_len?: number; long_road_trip?: boolean; altitude?: boolean; altitude_venue?: string | null;
  form: TeamForm | null; opp_form: TeamForm | null;
  venue_form?: TeamVenueForm | null; opp_venue_form?: TeamVenueForm | null;
  team_h2h?: TeamH2H | null; standings?: TeamStanding | null; opp_standings?: TeamStanding | null;
  importance?: GameImportance | null; referees?: RefCrew | null; pm_game?: PmGame | null;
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
  home_fatigue: { b2b: boolean; three_in_four: boolean; road_trip_len?: number; long_road_trip?: boolean; altitude?: boolean; altitude_venue?: string | null };
  away_fatigue: { b2b: boolean; three_in_four: boolean; road_trip_len?: number; long_road_trip?: boolean; altitude?: boolean; altitude_venue?: string | null };
  home_outs: OutPlayer[]; away_outs: OutPlayer[];
  home_venue_form?: TeamVenueForm | null; away_venue_form?: TeamVenueForm | null;
  team_h2h?: TeamH2H | null;
  home_standings?: TeamStanding | null; away_standings?: TeamStanding | null;
  importance?: GameImportance | null;
  referees?: RefCrew | null;
  pm?: PmGame | null;
}

export interface Injury { team: string; player_name: string; status: string; comment: string; source: string }

export interface DayData {
  date: string; generated_at: string;
  summary: {
    games: number; injury_source: string | null; injury_updated: string | null; picks: number;
    parlay_picks: number;
    lines_real: number; lines_estimated: number; games_pending: number; injury_pdf?: string | null;
    lines_sources: string[]; pm_sources?: string[]; referees_count?: number;
    history_updated: string | null; history_games: number; sim_n?: number;
  };
  games: Game[]; injuries: Injury[]; picks: Pick[];
  parlay_picks: ParlayPick[];
  safe_parlay: SafeParlay | null;
  parlay_config?: { min_odds: number; max_odds: number };
  players: Record<string, PlayerPayload>;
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
