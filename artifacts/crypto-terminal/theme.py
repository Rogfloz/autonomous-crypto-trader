"""AJS Innovation$ visual system: TradingView-dark, dense, monospaced numerics."""

BG = "#131722"
PANEL = "#1A1E2B"
GRID = "#1E222D"
LINE = "#2A2E39"
TEXT = "#D1D4DC"
MUTED = "#787B86"
BULL = "#089981"
BEAR = "#F23645"
EMA20 = "#2962FF"
EMA50 = "#FF6D00"
EMA200 = "#E040FB"
AMBER = "#F0B90B"

CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;700&display=swap');
html, body, [data-testid="stAppViewContainer"], .stApp {{ background:{BG} !important; color:{TEXT}; font-family:'IBM Plex Sans',sans-serif; }}
[data-testid="stHeader"] {{ background:transparent; height:0; }}
[data-testid="stToolbar"], #MainMenu, footer {{ visibility:hidden; }}
.block-container {{ padding:0.8rem 1.1rem 2rem !important; max-width:100% !important; }}
h1,h2,h3,h4 {{ font-family:'IBM Plex Sans',sans-serif; color:{TEXT}; letter-spacing:-0.01em; }}
div[data-testid="stVerticalBlockBorderWrapper"] {{ border-color:{LINE} !important; background:{PANEL}; border-radius:4px !important; }}
label, .stSelectbox label, .stRadio label {{ color:{MUTED} !important; font-size:10.5px !important; text-transform:uppercase; letter-spacing:.08em; }}
div[data-baseweb="select"] > div {{ background:{GRID} !important; border-color:{LINE} !important; border-radius:3px !important; min-height:34px; font-family:'JetBrains Mono',monospace; font-size:13px; }}
.stButton button, .stDownloadButton button {{ background:{GRID}; border:1px solid {LINE}; color:{TEXT}; border-radius:3px; font-family:'JetBrains Mono',monospace; font-size:12px; padding:.25rem .8rem; }}
.stButton button:hover, .stDownloadButton button:hover {{ border-color:{EMA20}; color:#fff; }}
.stButton button[kind="primary"] {{ background:{EMA20}; border-color:{EMA20}; color:#F4F6FB; }}
[data-testid="stTabs"] button {{ font-family:'JetBrains Mono',monospace; font-size:12px; color:{MUTED}; }}
[data-testid="stTabs"] button[aria-selected="true"] {{ color:{TEXT}; }}
[data-baseweb="tab-highlight"] {{ background:{EMA20} !important; }}
[data-baseweb="tab-border"] {{ background:{LINE} !important; }}
[data-testid="stDataFrame"] {{ border:1px solid {LINE}; border-radius:3px; }}
[data-testid="stPills"] button, [data-testid="stButtonGroup"] button {{ font-family:'JetBrains Mono',monospace; font-size:12px; border-radius:3px !important; }}
.st-key-fragment iframe {{ border-radius:3px; }}

.brand {{ display:flex; align-items:center; gap:10px; padding-top:22px; }}
.brand .mark {{ width:22px; height:22px; border-radius:3px; background:linear-gradient(135deg,{BULL} 0 50%,{BEAR} 50% 100%); }}
.brand b {{ font-size:15px; letter-spacing:.02em; }}
.brand span {{ color:{MUTED}; font-family:'JetBrains Mono',monospace; font-size:10.5px; display:block; letter-spacing:.12em; }}

.tick {{ display:flex; flex-wrap:wrap; gap:26px; align-items:flex-end; padding:8px 12px; background:{PANEL}; border:1px solid {LINE}; border-radius:4px; margin:6px 0 8px; }}
.tick .px {{ font-family:'JetBrains Mono',monospace; font-size:24px; font-weight:700; line-height:1; }}
.tick .k {{ color:{MUTED}; font-size:10px; letter-spacing:.1em; text-transform:uppercase; }}
.tick .v {{ font-family:'JetBrains Mono',monospace; font-size:13px; }}
.up {{ color:{BULL}; }} .dn {{ color:{BEAR}; }} .mut {{ color:{MUTED}; }}
.badge {{ font-family:'JetBrains Mono',monospace; font-size:10.5px; padding:2px 7px; border-radius:2px; letter-spacing:.08em; border:1px solid {LINE}; }}
.badge.live {{ color:{BULL}; border-color:{BULL}55; background:{BULL}14; }}
.badge.demo {{ color:{AMBER}; border-color:{AMBER}55; background:{AMBER}14; }}
.badge.off {{ color:{MUTED}; }}
.badge.on {{ color:{EMA20}; border-color:{EMA20}66; background:{EMA20}14; }}

.banner {{ border:1px solid {AMBER}66; background:{AMBER}12; color:{AMBER}; padding:9px 12px; border-radius:3px; font-size:12.5px; margin-bottom:8px; font-family:'JetBrains Mono',monospace; }}
.banner b {{ letter-spacing:.08em; }}
.errbox {{ border:1px solid {BEAR}55; background:{BEAR}10; color:#F7A1A9; padding:8px 12px; border-radius:3px; font-size:12px; margin-bottom:8px; font-family:'JetBrains Mono',monospace; }}

.kpis {{ display:grid; grid-template-columns:repeat(5,minmax(0,1fr)); gap:1px; background:{LINE}; border:1px solid {LINE}; border-radius:4px; overflow:hidden; margin-bottom:8px; }}
.kpi {{ background:{PANEL}; padding:9px 12px; }}
.kpi .k {{ color:{MUTED}; font-size:10px; letter-spacing:.1em; text-transform:uppercase; }}
.kpi .v {{ font-family:'JetBrains Mono',monospace; font-size:18px; font-weight:500; margin-top:2px; }}
@media (max-width:768px) {{ .kpis {{ grid-template-columns:repeat(2,1fr); }} }}

.sec {{ color:{MUTED}; font-size:10.5px; letter-spacing:.12em; text-transform:uppercase; margin:2px 0 6px; display:flex; justify-content:space-between; }}
.book {{ font-family:'JetBrains Mono',monospace; font-size:11.5px; }}
.book .row {{ position:relative; display:flex; justify-content:space-between; padding:1.5px 6px; }}
.book .bar {{ position:absolute; right:0; top:0; bottom:0; opacity:.16; }}
.book .row span {{ position:relative; }}
.book .mid {{ text-align:center; padding:5px 0; font-size:14px; font-weight:700; border-top:1px solid {LINE}; border-bottom:1px solid {LINE}; margin:3px 0; }}
.feed {{ max-height:300px; overflow-y:auto; }}
.sig {{ border-left:2px solid {LINE}; padding:6px 9px; margin-bottom:6px; background:{GRID}; font-size:12px; }}
.sig.BUY {{ border-left-color:{BULL}; }} .sig.SELL {{ border-left-color:{BEAR}; }}
.sig .h {{ display:flex; justify-content:space-between; font-family:'JetBrains Mono',monospace; font-size:11px; }}
.sig p {{ margin:4px 0 0; color:{TEXT}; opacity:.85; line-height:1.4; }}
.empty {{ color:{MUTED}; font-size:12px; padding:14px 6px; text-align:center; border:1px dashed {LINE}; border-radius:3px; }}
.kv {{ display:flex; justify-content:space-between; font-family:'JetBrains Mono',monospace; font-size:12px; padding:3px 0; border-bottom:1px solid {GRID}; }}
.kv span:first-child {{ color:{MUTED}; }}
.legend {{ font-family:'JetBrains Mono',monospace; font-size:11px; color:{MUTED}; display:flex; gap:14px; margin-bottom:4px; }}
.legend i {{ display:inline-block; width:10px; height:2px; vertical-align:middle; margin-right:4px; }}
</style>
"""
