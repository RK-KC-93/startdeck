EDITOR_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>StartDeck Layout Editor</title>
<style>
  * { box-sizing: border-box; }
  html, body {
    margin: 0; padding: 0; height: 100%;
    background: #0b0c10; color: #f1f5f9;
    font-family: "Segoe UI", Roboto, Arial, sans-serif;
    font-size: 14px;
  }
  .topbar {
    display: flex; align-items: center; justify-content: space-between;
    padding: 10px 18px; background: #14161f; border-bottom: 1px solid #262a3b;
  }
  .brand { font-size: 18px; font-weight: 700; color: #f8fafc; }
  .brand span { color: #818cf8; }
  .url-pill {
    background: #1d2130; border: 1px solid #334155; border-radius: 999px;
    padding: 5px 14px; font-size: 13px; color: #94a3b8;
  }
  .url-pill b { color: #38bdf8; }
  .actions { display: flex; gap: 8px; align-items: center; }
  button {
    background: #232738; color: #f1f5f9; border: 1px solid #363c54;
    border-radius: 8px; padding: 7px 14px; font-size: 13px; font-weight: 600;
    cursor: pointer;
  }
  button:hover { background: #2d3348; }
  button.primary { background: #6366f1; border-color: #818cf8; color: #fff; }
  button.primary:hover { background: #4f46e5; }
  button.danger { background: #3f1d24; border-color: #ef4444; color: #fecaca; }
  button.danger:hover { background: #5c2430; }
  button.sm { padding: 4px 9px; font-size: 12px; }

  .net-drawer {
    display: none; padding: 12px 18px; background: #11131b;
    border-bottom: 1px solid #262a3b; gap: 16px; align-items: center; flex-wrap: wrap;
  }
  .net-drawer.open { display: flex; }
  .net-drawer label { color: #94a3b8; font-size: 13px; display: flex; align-items: center; gap: 6px; }
  .net-drawer input[type="text"] {
    width: 280px; background: #1a1d2a; color: #f1f5f9; border: 1px solid #334155;
    border-radius: 6px; padding: 6px 10px; font-size: 13px;
  }

  .workspace {
    display: flex; height: calc(100vh - 54px); overflow: hidden;
  }
  .left-pane {
    flex: 1; display: flex; flex-direction: column; padding: 14px 18px; overflow-y: auto;
  }
  .right-pane {
    width: 360px; background: #12141c; border-left: 1px solid #262a3b;
    padding: 16px; overflow-y: auto;
  }

  .tab-strip {
    display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-bottom: 10px;
  }
  .tab-pill {
    position: relative; display: inline-flex; align-items: center; gap: 5px;
    padding: 7px 14px; border-radius: 10px; background: #181b26;
    border: 1px solid #2a2f42; color: #94a3b8; font-weight: 600; cursor: pointer;
  }
  .tab-pill.active { background: #272546; border-color: #6366f1; color: #fff; }
  .tab-pill.tab-clock { background: #12222d; border-color: #244c63; color: #7dd3fc; }
  .tab-pill.tab-clock.active { background: #163447; border-color: #38bdf8; color: #fff; }
  .tab-pill.tab-home { background: #122420; border-color: #235246; color: #6ee7b7; }
  .tab-pill.tab-home.active { background: #163830; border-color: #34d399; color: #fff; }
  .tab-pill.tab-media { background: #1d1830; border-color: #3d3166; color: #c4b5fd; }
  .tab-pill.tab-media.active { background: #2c2252; border-color: #818cf8; color: #fff; }
  .mh-preview {
    flex: 1; overflow: hidden; display: flex; flex-direction: column; gap: 8px; min-height: 0;
  }
  .mh-preview .banner-nowplay { flex: 1 1 0 !important; min-height: 0; }
  .banner-nowplay.np_tight .np-src-bar { margin-bottom: 4px; }
  .banner-nowplay.np_tight .np-src-seg { height: 34px; padding: 2px; }
  .banner-nowplay.np_tight .np-art { width: 32px; height: 32px; }
  .banner-nowplay.np_tight .np-prog-row { margin: 3px 0; }
  .banner-nowplay.np_tight .np-appvol { height: 30px; padding: 2px 6px; margin-top: 4px; }
  .banner-nowplay.np_tight .np-av-mute { width: 36px; height: 24px; }
  .banner-nowplay.np_tight .np-av-track { height: 24px; }
  .banner-nowplay.np_ultra { padding: 5px 10px; }
  .banner-nowplay.np_ultra .np-src-bar { margin-bottom: 2px; }
  .banner-nowplay.np_ultra .np-src-seg { height: 26px; padding: 2px; }
  .banner-nowplay.np_ultra .np-src-opt { font-size: 11px; }
  .banner-nowplay.np_ultra .np-art { width: 24px; height: 24px; }
  .banner-nowplay.np_ultra .np-prog-row { margin: 2px 0; }
  .banner-nowplay.np_ultra .np-appvol { height: 24px; padding: 1px 5px; margin-top: 3px; }
  .banner-nowplay.np_ultra .np-av-mute { width: 30px; height: 18px; }
  .banner-nowplay.np_ultra .np-av-track { height: 18px; }
  .tab-del-x {
    position: absolute; top: -6px; right: -6px; width: 17px; height: 17px;
    border-radius: 50%; background: #3f1d24; border: 1px solid #ef4444;
    color: #fecaca; font-size: 11px; font-weight: 700; line-height: 1; padding: 0;
    display: flex; align-items: center; justify-content: center; cursor: pointer;
  }
  .tab-del-x:hover { background: #dc2626; color: #fff; }

  .tab-opts {
    display: flex; gap: 12px; flex-wrap: wrap; align-items: center;
    background: #14161f; border: 1px solid #262a3b; border-radius: 12px;
    padding: 10px 14px; margin-bottom: 14px;
  }
  .tab-opts label {
    display: flex; align-items: center; gap: 6px; font-size: 12px; color: #cbd5e1;
  }
  .tab-opts input[type="number"], .tab-opts select {
    background: #1d2130; color: #f1f5f9; border: 1px solid #334155;
    border-radius: 6px; padding: 4px 8px; font-size: 12px; width: 68px;
  }
  .tab-opts select { width: auto; }

  .preview-frame {
    flex: 1; background: #0a0b10; border: 1px solid #262a3b; border-radius: 16px;
    padding: 12px; display: flex; flex-direction: column; min-height: 360px; overflow: hidden;
  }
  .device-bar {
    display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
    margin-bottom: 6px; font-size: 12px; color: #94a3b8;
  }
  .conn-bar {
    display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
    margin-bottom: 8px; font-size: 12px; color: #94a3b8;
  }
  .conn-chip {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 4px 10px; border-radius: 999px;
    background: #141824; border: 1px solid #2b3248; color: #cbd5e1;
    font-size: 11px; font-weight: 600; cursor: pointer;
  }
  .conn-chip:hover { border-color: #6366f1; color: #fff; }
  .conn-chip.active { background: #1e1b4b; border-color: #818cf8; color: #fff; }
  .conn-dot { width: 7px; height: 7px; border-radius: 50%; background: #4ade80; box-shadow: 0 0 6px #4ade80; }
  .conn-dot.off { background: #64748b; box-shadow: none; }
  .conn-act {
    background: #181b26; border: 1px solid #334155; color: #cbd5e1;
    border-radius: 6px; padding: 3px 8px; font-size: 11px; cursor: pointer;
  }
  .conn-act:hover { border-color: #6366f1; color: #fff; }
  .conn-act.danger:hover { border-color: #ef4444; color: #fecaca; }
  .device-bar select, .device-bar input[type="number"] {
    background: #1d2130; color: #f1f5f9; border: 1px solid #334155;
    border-radius: 6px; padding: 4px 8px; font-size: 12px;
  }
  .device-bar input[type="number"] { width: 66px; }
  .orient-seg {
    position: relative; display: inline-flex; background: #181b26;
    border: 1px solid #2a2f42; border-radius: 8px; padding: 2px; user-select: none;
  }
  .orient-thumb {
    position: absolute; top: 2px; bottom: 2px; left: 2px; width: calc(50% - 2px);
    background: #6366f1; border-radius: 6px;
    transition: transform 0.2s cubic-bezier(0.2, 0.8, 0.2, 1);
  }
  .orient-seg.portrait .orient-thumb { transform: translateX(100%); }
  .orient-opt {
    position: relative; z-index: 1; flex: 1; min-width: 78px; text-align: center;
    padding: 3px 10px; font-size: 12px; font-weight: 600; color: #94a3b8;
    cursor: pointer; transition: color 0.2s;
  }
  .orient-opt.active { color: #ffffff; }
  .tablet-stage {
    flex: 1; display: flex; align-items: center; justify-content: center; gap: 10px;
    overflow: hidden; position: relative; min-height: 260px;
  }
  .row-flex-gutter {
    display: flex; flex-direction: column; flex-shrink: 0; width: 136px; box-sizing: border-box;
  }
  .row-flex-col {
    display: flex; flex-direction: column; width: 100%;
  }
  .rf-slot {
    min-height: 0; display: flex; align-items: center; justify-content: flex-end;
  }
  .rf-pill {
    display: flex; align-items: center; justify-content: space-between; gap: 4px; width: 100%;
    background: #181b26; border: 1px solid #2a2f42; border-radius: 8px;
    padding: 3px 6px; font-size: 11px; color: #cbd5e1; white-space: nowrap;
  }
  .rf-lbl { overflow: hidden; text-overflow: ellipsis; color: #94a3b8; }
  .rf-btns { display: flex; align-items: center; gap: 4px; }
  .rf-pill button { padding: 1px 6px; font-size: 11px; border-radius: 5px; }
  .rf-pill button:disabled { opacity: 0.35; cursor: default; }
  .tablet-bezel-slot {
    position: relative; flex-shrink: 0; overflow: visible;
  }
  .tablet-bezel {
    position: absolute; top: 0; left: 0;
    background: #161822; border: 3px solid #33394e; border-radius: 24px;
    padding: 14px; box-shadow: 0 18px 48px rgba(0,0,0,0.65);
    transform-origin: top left; flex-shrink: 0;
  }
  .tablet-screen {
    position: relative;
    background: #000000; border-radius: 8px; overflow: hidden;
    display: flex; flex-direction: column; padding: 6px;
  }
  .tablet-screen.compact-h .np-src-seg { height: 32px; padding: 2px; }
  .tablet-screen.compact-h .np-src-opt { font-size: 12px; }
  .tablet-screen.compact-h .np-art { width: 30px; height: 30px; }
  .tablet-screen.compact-h .np-prog-row { margin: 3px 0; }
  .tablet-screen.compact-h .np-appvol { height: 28px; padding: 2px 6px; }
  .tablet-screen.compact-h .np-av-mute { width: 34px; height: 22px; }
  .tablet-screen.compact-h .np-av-track { height: 22px; }
  .tablet-screen.compact-h .stat-mock .val { font-size: 17px; }
  .tablet-screen.compact-h .stat-mock .lbl, .tablet-screen.compact-h .stat-mock .sub { font-size: 9px; }
  .tablet-screen.compact-h .tile-card img { width: 24px; height: 24px; }
  .tablet-screen.compact-h .tile-lbl { font-size: 12px; }
  .tablet-screen.compact-h .tablet-tab { font-size: 11px; }
  .tablet-screen.compact-w .stat-mock .val { font-size: 18px; }
  .tablet-screen.compact-w .tablet-tab { font-size: 11px; }
  .tablet-screen.compact-w .ed-vol-mute { width: 44px; }
  .tablet-screen.compact-w .banner-volume { padding: 6px 8px; }
  .tablet-screen.compact-w .banner-nowplay { padding: 6px 8px; }
  .tablet-screen.large-scr .stat-mock .val { font-size: 26px; }
  .tablet-screen.large-scr .tile-card img { width: 42px; height: 42px; }
  .tablet-screen.large-scr .tile-lbl { font-size: 16px; }
  .tablet-screen.large-scr .tablet-tab { font-size: 15px; }
  .tablet-main {
    position: relative; z-index: 1;
    height: 89%; display: flex; flex-direction: column; overflow: hidden;
  }
  .tablet-nav {
    height: 11%; position: relative; z-index: 1; overflow: hidden; padding: 4px 2px 2px 2px;
  }
  .tablet-nav-tabs {
    position: relative; z-index: 1; width: 100%; height: 100%;
    display: flex; align-items: stretch; gap: 8px; padding: 3px 2px;
  }
  .tablet-tab {
    flex: 1; display: flex; align-items: center; justify-content: center;
    border-radius: 12px; background: rgba(8, 8, 12, 0.88);
    border: 1px solid rgba(148, 163, 184, 0.16);
    box-shadow: 0 6px 16px rgba(0, 0, 0, 0.48); backdrop-filter: blur(6px);
    color: #94a3b8; font-size: 13px; font-weight: 700; cursor: pointer;
  }
  .tablet-tab.active {
    background: rgba(24, 22, 46, 0.92); border-color: #6366f1;
    box-shadow: 0 6px 18px rgba(99, 102, 241, 0.35); color: #fff;
  }
  .preview-banners { display: flex; flex-direction: column; flex-shrink: 0; }
  .banner-stats {
    display: grid; grid-template-columns: repeat(3, 1fr); min-height: 0; overflow: hidden;
  }
  .stat-mock {
    background: rgba(5, 7, 11, 0.90); border: 1px solid #182030;
    display: flex; flex-direction: column; align-items: center; justify-content: center;
  }
  .stat-mock .lbl { font-size: 11px; color: #94a3b8; text-transform: uppercase; letter-spacing: 1px; }
  .stat-mock .val { font-size: 22px; font-weight: 700; color: #38bdf8; }
  .stat-mock .sub { font-size: 11px; color: #64748b; }
  .banner-nowplay {
    min-height: 0; overflow: hidden; background: rgba(7, 6, 12, 0.90); border: 1px solid #201c34;
    padding: 8px 14px; display: flex; flex-direction: column; position: relative;
  }
  .banner-clockplay {
    min-height: 0; overflow: hidden; background: rgba(7, 6, 12, 0.90); border: 1px solid #201c34;
    padding: 8px 14px; display: flex; align-items: center; justify-content: space-between;
    position: relative;
  }
  .np-src-bar {
    margin-bottom: 8px; flex-shrink: 0;
  }
  .np-src-seg {
    display: flex; align-items: stretch; height: 46px; padding: 4px;
    background: rgba(3, 4, 8, 0.92); border: 1px solid rgba(148, 163, 184, 0.18);
    border-radius: 14px; gap: 4px;
  }
  .np-src-opt {
    flex: 1; display: flex; align-items: center; justify-content: center; gap: 7px;
    border-radius: 10px; font-size: 14px; font-weight: 700; color: #94a3b8;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; padding: 0 8px;
  }
  .np-src-opt.active {
    background: rgba(99, 102, 241, 0.44); border: 1px solid #818cf8;
    box-shadow: 0 4px 14px rgba(99, 102, 241, 0.35); color: #fff;
  }
  .np-src-more {
    width: 60px; flex-shrink: 0; display: flex; align-items: center; justify-content: center;
    font-size: 14px; font-weight: 700; color: #cbd5e1;
    border-left: 1px solid rgba(148, 163, 184, 0.22);
  }
  .np-src-dot { width: 8px; height: 8px; border-radius: 4px; background: #64748b; flex-shrink: 0; }
  .np-src-dot.play { background: #4ade80; }
  .np-top {
    position: relative; z-index: 1; display: flex; align-items: center; gap: 10px; min-width: 0; flex-shrink: 0;
  }
  .np-appvol {
    height: 36px; margin-top: 6px; padding: 4px 8px; flex-shrink: 0;
    background: rgba(4, 6, 10, 0.88); border: 1px solid rgba(148, 163, 184, 0.16);
    border-radius: 12px; display: flex; align-items: center; gap: 8px;
  }
  .np-av-mute {
    width: 42px; height: 28px; border-radius: 8px; flex-shrink: 0;
    background: rgba(35, 42, 60, 0.85); border: 1px solid #3b465e;
    display: flex; align-items: center; justify-content: center; font-size: 14px; color: #e2e8f0;
  }
  .np-av-mute.muted { background: rgba(239, 68, 68, 0.25); border-color: #ef4444; color: #fecaca; }
  .np-av-track { position: relative; flex: 1; height: 28px; }
  .np-av-bars { position: absolute; inset: 0; }
  .np-av-bar {
    position: absolute; bottom: 0; border-radius: 3px 3px 1px 1px;
    background: rgba(148, 163, 184, 0.22);
  }
  .np-av-bar.on { background: #38bdf8; }
  .np-av-bar.on.muted { background: #64748b; }
  .np-av-pct {
    position: absolute; top: 0; left: 2px; z-index: 2;
    font-size: 11px; font-weight: 700; color: #f8fafc; text-shadow: 0 1px 3px rgba(0,0,0,0.85);
  }
  .np-prog-row {
    display: flex; align-items: center; gap: 8px; margin: 6px 0; flex-shrink: 0;
  }
  .np-time {
    width: 38px; font-size: 11px; color: #94a3b8; font-weight: 700; flex-shrink: 0;
  }
  .np-time.r { text-align: right; }
  .np-prog {
    flex: 1; position: relative; height: 8px; background: #2c2745; border-radius: 4px;
  }
  .np-prog-fill { width: 38%; height: 8px; background: #6366f1; border-radius: 4px; }
  .np-prog-thumb {
    position: absolute; top: -4px; left: 38%; width: 14px; height: 14px;
    margin-left: -7px; border-radius: 7px; background: #fff;
    box-shadow: 0 1px 5px rgba(0,0,0,0.65); display: none;
  }
  .np-stage {
    flex: 1; min-height: 0; position: relative; display: flex; align-items: center; justify-content: center; overflow: hidden;
  }
  .ed-waves {
    position: absolute; inset: 0; pointer-events: none; z-index: 0;
  }
  .ed-waves canvas { width: 100%; height: 100%; display: block; }
  .np-left { display: flex; align-items: center; gap: 12px; min-width: 0; overflow: hidden; }
  .np-art { width: 44px; height: 44px; border-radius: 10px; background: #2b2540; flex-shrink: 0; overflow: hidden; position: relative; }
  .np-art img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .np-ctrls { position: relative; z-index: 1; display: flex; align-items: center; justify-content: center; gap: 8px; flex-shrink: 0; }
  .np-btn {
    width: 50px; height: 46px; border-radius: 14px;
    background: rgba(28, 25, 48, 0.72); border: 1px solid rgba(148, 163, 184, 0.25);
    box-shadow: 0 10px 24px rgba(0, 0, 0, 0.55); backdrop-filter: blur(8px);
    display: flex; align-items: center; justify-content: center; color: #e2e8f0; font-size: 15px;
  }
  .np-btn.seek { width: 52px; font-size: 13px; font-weight: 700; }
  .np-btn.prim {
    width: 92px; height: 52px; border-radius: 16px; background: #6366f1; border-color: #818cf8;
    box-shadow: 0 12px 30px rgba(0, 0, 0, 0.6), 0 0 20px rgba(99, 102, 241, 0.35);
    color: #fff; font-size: 18px;
  }
  .banner-nowplay .np-ctrls { width: 100%; height: 100%; align-items: stretch; gap: 10px; padding: 8px 4px 4px 4px; }
  .banner-nowplay .np-btn { flex: 1 1 0; width: auto; height: 100%; min-width: 0; font-size: 15px; border-radius: 16px; }
  .banner-nowplay .np-btn.seek { width: auto; font-size: 14px; font-weight: 700; }
  .banner-nowplay .np-btn.prim { flex: 2 1 0; width: auto; height: 100%; min-width: 0; font-size: 18px; border-radius: 16px; }
  .banner-clockplay .np-btn.prim {
    width: 72px; height: 48px; border-radius: 14px; font-size: 16px;
  }
  .banner-volume {
    min-height: 0; overflow: hidden; background: rgba(5, 8, 12, 0.90);
    border: 1px solid #1a2230; padding: 10px 12px;
    display: flex; align-items: stretch; gap: 12px;
  }
  .ed-vol-mute {
    width: 58px; height: 100%; border-radius: 12px; flex-shrink: 0;
    background: rgba(35, 42, 60, 0.85); border: 1px solid #3b465e;
    display: flex; align-items: center; justify-content: center; color: #e2e8f0; font-size: 20px;
  }
  .ed-vol-mute.muted { background: rgba(239, 68, 68, 0.25); border-color: #ef4444; color: #fecaca; }
  .ed-vol-track {
    position: relative; flex: 1; height: 100%;
  }
  .ed-vol-bars {
    position: absolute; inset: 0;
  }
  .ed-vol-bar {
    position: absolute; bottom: 0; border-radius: 4px 4px 2px 2px;
    background: rgba(148, 163, 184, 0.22);
  }
  .ed-vol-bar.on { background: #4ade80; }
  .ed-vol-bar.on.muted { background: #64748b; }
  .ed-vol-pct {
    position: absolute; top: 0; left: 2px; z-index: 2;
    font-size: 13px; font-weight: 700; color: #f8fafc;
    text-shadow: 0 1px 3px rgba(0,0,0,0.8);
  }
  .grid-preview {
    display: grid; flex: 1; min-height: 0;
  }
  .tile-card {
    background: #07070b; border: 2px solid #1c2030; border-radius: 14px;
    padding: 6px; cursor: grab; min-height: 0;
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    position: relative; text-align: center; user-select: none; overflow: hidden;
  }
  .tile-card.selected { box-shadow: 0 0 0 2px #fff, 0 0 16px rgba(99, 102, 241, 0.5); }
  .tile-card.spacer { opacity: 0.4; border-style: dashed; background: transparent !important; }
  .tile-card img { width: 34px; height: 34px; margin-bottom: 4px; pointer-events: none; }
  .tile-badge {
    position: absolute; top: 4px; left: 6px; font-size: 9px;
    color: #94a3b8; text-transform: uppercase; opacity: 0.75;
  }
  .tile-moves {
    position: absolute; top: 4px; right: 5px; display: flex; gap: 2px;
  }
  .tile-moves button {
    padding: 1px 5px; font-size: 10px; border-radius: 4px; background: #12141c;
  }
  .tile-lbl { font-weight: 700; font-size: 14px; color: #f8fafc; word-break: break-word; }

  .add-tile-bar {
    margin-top: 10px; display: flex; gap: 10px; align-items: center;
  }

  .inspector h3 { margin: 0 0 12px 0; font-size: 15px; color: #f8fafc; }
  .field { margin-bottom: 12px; }
  .field label { display: block; font-size: 12px; color: #94a3b8; margin-bottom: 4px; }
  .field input[type="text"], .field select {
    width: 100%; background: #1b1e2b; color: #f1f5f9;
    border: 1px solid #334155; border-radius: 8px; padding: 8px 10px; font-size: 13px;
  }
  .field input[type="color"] {
    width: 100%; height: 36px; border: 1px solid #334155;
    border-radius: 8px; background: #1b1e2b; cursor: pointer;
  }
  .app-list {
    max-height: 210px; overflow-y: auto; border: 1px solid #2b3042;
    border-radius: 8px; background: #0e1017; margin-top: 6px;
  }
  .app-row {
    display: flex; align-items: center; gap: 8px; padding: 7px 10px;
    border-bottom: 1px solid #1c202d; cursor: pointer; font-size: 13px;
  }
  .app-row:hover { background: #23273a; }
  .app-row img { width: 20px; height: 20px; }
  .app-badge {
    margin-left: auto; font-size: 10px; font-weight: 700; color: #a5b4fc;
    background: #23213c; border: 1px solid #3c366b; border-radius: 6px;
    padding: 1px 6px; flex-shrink: 0;
  }
  .input-row { display: flex; gap: 6px; align-items: center; }
  .toast {
    position: fixed; bottom: 18px; right: 18px; background: #16a34a; color: #fff;
    padding: 10px 18px; border-radius: 10px; font-weight: 600; display: none;
    box-shadow: 0 6px 20px rgba(0,0,0,0.4);
  }
</style>
</head>
<body>
<div class="topbar">
  <div class="brand">Start<span>Deck</span> Layout Editor</div>
  <div class="url-pill">Tablet URL: <b id="tablet_url">http://...</b></div>
  <div class="actions">
    <span class="url-pill" id="ed_ver_pill" style="padding:4px 10px;font-size:12px;">v...</span>
    <button id="btn_chk_upd" onclick="checkForUpdates()">Check Updates</button>
    <button onclick="toggleNet()">Network</button>
    <button class="danger" onclick="resetConfig()">Reset Default</button>
    <button class="primary" onclick="saveConfig()">Save &amp; Sync</button>
  </div>
</div>

<div class="net-drawer" id="upd_banner" style="background:#172554;border-color:#2563eb;justify-content:space-between;">
  <span id="upd_msg" style="color:#e2e8f0;font-weight:600;"></span>
  <div style="display:flex;gap:8px;align-items:center;">
    <button class="primary sm" id="btn_apply_upd" onclick="applyUpdateNow()">Update &amp; Restart</button>
    <button class="sm" onclick="document.getElementById('upd_banner').classList.remove('open')">Dismiss</button>
  </div>
</div>

<div class="net-drawer" id="net_drawer">
  <label>Allowed IPs (comma-separated):
    <input type="text" id="net_ips" placeholder="127.0.0.1, 192.168.0.132">
  </label>
  <label>
    <input type="checkbox" id="net_lan"> Allow any device on local Wi-Fi (RFC1918 LAN)
  </label>
  <label>
    <input type="checkbox" id="net_autoupdate"> Auto-update on startup
  </label>
</div>

<div class="workspace">
  <div class="left-pane">
    <div class="tab-strip" id="tab_strip"></div>
    <div class="tab-opts" id="tab_opts"></div>
    <div class="preview-frame" id="preview_frame">
      <div class="device-bar">
        <span>Devices:</span>
        <div id="conn_list" style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;"></div>
        <button type="button" class="conn-act" id="btn_dev_rename" style="display:none;" onclick="renameSelectedDevice()">Rename</button>
        <button type="button" class="conn-act" id="btn_dev_reset" style="display:none;" onclick="resetDeviceToDefault()">Use Default</button>
        <button type="button" class="conn-act danger" id="btn_dev_del" style="display:none;" onclick="removeSelectedDevice()">Remove</button>
        <label style="display:inline-flex;align-items:center;gap:5px;cursor:pointer;color:#cbd5e1;font-size:12px;">
          <input type="checkbox" id="ed_wave_bg" onchange="LAY.wave_bg=this.checked; if(!this.checked) clearEditorWave();"> Bg Wave
        </label>
        <span id="dev_scale_lbl" style="margin-left:auto;color:#64748b;"></span>
        <button class="primary sm" id="btn_add_tile" onclick="addTile()">+ Add Tile</button>
      </div>
      <div class="tablet-stage" id="tablet_stage">
        <div class="row-flex-gutter" id="row_flex_gutter">
          <div class="row-flex-col" id="row_flex_col"></div>
        </div>
        <div class="tablet-bezel-slot" id="tablet_bezel_slot">
          <div class="tablet-bezel" id="tablet_bezel">
            <div class="tablet-screen" id="tablet_screen">
              <canvas id="ed_wave_cv" style="position:absolute;inset:0;width:100%;height:100%;z-index:0;pointer-events:none;"></canvas>
              <div class="tablet-main" id="tablet_main">
                <div class="preview-banners" id="preview_banners"></div>
                <div class="grid-preview" id="grid_preview"></div>
              </div>
              <div class="tablet-nav" id="tablet_nav">
                <div class="tablet-nav-tabs" id="tablet_nav_tabs"></div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>

  <div class="right-pane inspector" id="inspector">
    <h3>Tile Inspector</h3>
    <div id="insp_body" style="color:#64748b;">Select a tile in the grid to customize it.</div>
  </div>
</div>

<div class="toast" id="toast">Saved &amp; Synced!</div>

<script>
let CFG = null;
let APPS = [];
let activeTabIdx = 0;
let editingScreensaver = false;
let editingMedia = false;
let selectedTileIdx = -1;
let dragIdx = -1;

const HOTKEY_PRESETS = [
  ["", "Custom Hotkey..."],
  ["clip", "Save Clip (Alt+F10)"],
  ["discord_mute", "Discord Mic Mute (Ctrl+Shift+M)"],
  ["discord_deafen", "Discord Deafen (Ctrl+Shift+D)"],
  ["game_bar", "Xbox Game Bar (Win+G)"],
  ["nv_overlay", "NVIDIA Overlay (Alt+Z)"],
  ["perf_overlay", "Perf Overlay (Alt+R)"],
  ["cmd_palette", "VS Code Cmd Palette (Ctrl+Shift+P)"],
  ["toggle_term", "VS Code Toggle Term (Ctrl+`)"],
  ["format_doc", "Format Document (Shift+Alt+F)"],
  ["snip", "Screenshot Snip (Win+Shift+S)"],
  ["task_mgr", "Task Manager (Ctrl+Shift+Esc)"],
  ["show_desktop", "Show Desktop (Win+D)"]
];

const KEY_PRESETS = [
  ["vol_down", "Volume Down"],
  ["mute", "Mute"],
  ["vol_up", "Volume Up"],
  ["prev", "Previous Track"],
  ["play_pause", "Play / Pause"],
  ["next", "Next Track"]
];

const SYS_PRESETS = [
  ["lock", "Lock PC"],
  ["display_off", "Display Off"],
  ["reload", "Reload Deck"]
];

function toast(msg, err) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.background = err ? "#dc2626" : "#16a34a";
  el.style.display = "block";
  setTimeout(() => { el.style.display = "none"; }, 2200);
}

function toggleNet() {
  document.getElementById("net_drawer").classList.toggle("open");
}

function hexTint(hex) {
  if (!hex || hex.length !== 7 || hex[0] !== "#") return "#1a1a24";
  const r = Math.min(255, Math.floor(parseInt(hex.substr(1, 2), 16) * 0.14 + 18));
  const g = Math.min(255, Math.floor(parseInt(hex.substr(3, 2), 16) * 0.14 + 18));
  const b = Math.min(255, Math.floor(parseInt(hex.substr(5, 2), 16) * 0.14 + 24));
  return `rgba(${r},${g},${b},0.78)`;
}

async function init() {
  const [cRes, aRes] = await Promise.all([
    fetch("/api/config"),
    fetch("/installed_apps")
  ]);
  const cData = await cRes.json();
  const aData = await aRes.json();
  CFG = cData.config;
  if (!CFG.screensaver) {
    CFG.screensaver = { style: "digital", hour24: true, show_seconds: false, show_widgets: true, show_player: true, show_clock_tab: true, idle_timeout: 5, idle_dim: true, offline_sleep_min: 10 };
  } else {
    if (typeof CFG.screensaver.idle_timeout !== "number") CFG.screensaver.idle_timeout = 5;
    if (typeof CFG.screensaver.idle_dim !== "boolean") CFG.screensaver.idle_dim = true;
    if (typeof CFG.screensaver.offline_sleep_min !== "number") CFG.screensaver.offline_sleep_min = 10;
  }
  if (!CFG.devices || typeof CFG.devices !== "object") CFG.devices = {};
  LAY = CFG;
  APPS = aData.apps || [];
  document.getElementById("tablet_url").textContent = `http://${cData.lan_ip}:${cData.port}`;
  const verPill = document.getElementById("ed_ver_pill");
  if (verPill) verPill.textContent = `v${cData.version || "0.0.1+1"} (${cData.channel || "prerelease"})`;
  document.getElementById("net_ips").value = (CFG.allowed_ips || []).join(", ");
  document.getElementById("net_lan").checked = !!CFG.allow_lan;
  document.getElementById("net_autoupdate").checked = (CFG.auto_update !== false);
  document.getElementById("ed_wave_bg").checked = (LAY.wave_bg !== false);
  renderAll();
  pollLivePreview();
  await pollConnectedDevices(true);
  setInterval(pollConnectedDevices, 2000);
  pollAudioPreview();
  drawEditorWave();
  setInterval(applyLivePreview, 1000);
}

function curTab() {
  return LAY.tabs[activeTabIdx] || LAY.tabs[0];
}

function renderAll() {
  renderTabs();
  renderTabOpts();
  renderGrid();
  renderInspector();
}

function renderTabs() {
  const strip = document.getElementById("tab_strip");
  strip.innerHTML = "";

  const svPill = document.createElement("div");
  svPill.className = "tab-pill tab-clock" + (editingScreensaver ? " active" : "");
  svPill.title = "Built-in tab (cannot be deleted)";
  svPill.textContent = "Clock";
  svPill.onclick = () => { editingScreensaver = true; editingMedia = false; selectedTileIdx = -1; renderAll(); };
  strip.appendChild(svPill);

  LAY.tabs.forEach((t, idx) => {
    const p = document.createElement("div");
    const lockedCls = (idx === 0) ? " tab-home" : "";
    p.className = "tab-pill" + lockedCls + (!editingScreensaver && !editingMedia && idx === activeTabIdx ? " active" : "");
    if (idx === 0) p.title = "Built-in tab (cannot be deleted)";
    p.textContent = t.name;
    p.onclick = () => { editingScreensaver = false; editingMedia = false; activeTabIdx = idx; selectedTileIdx = -1; renderAll(); };
    if (idx > 0) {
      const delX = document.createElement("button");
      delX.className = "tab-del-x";
      delX.title = "Delete tab";
      delX.textContent = "×";
      delX.onclick = (e) => {
        e.stopPropagation();
        if (!confirm(`Delete tab "${t.name}"? All tiles in this tab will be removed.`)) return;
        LAY.tabs.splice(idx, 1);
        if (idx < activeTabIdx) {
          activeTabIdx--;
        } else if (idx === activeTabIdx) {
          activeTabIdx = Math.min(activeTabIdx, LAY.tabs.length - 1);
          selectedTileIdx = -1;
        }
        renderAll();
      };
      p.appendChild(delX);
    }
    strip.appendChild(p);
    if (idx === 0) {
      const mPill = document.createElement("div");
      mPill.className = "tab-pill tab-media" + (editingMedia ? " active" : "");
      mPill.title = "Built-in tab (cannot be deleted)";
      mPill.textContent = "Media";
      mPill.onclick = () => { editingScreensaver = false; editingMedia = true; selectedTileIdx = -1; renderAll(); };
      strip.appendChild(mPill);
    }
  });

  const add = document.createElement("button");
  add.className = "sm primary";
  add.textContent = "+ Add Tab";
  add.onclick = () => {
    const name = prompt("New tab name:", "Custom");
    if (!name || !name.trim()) return;
    LAY.tabs.push({
      id: "tab_" + Date.now(),
      name: name.trim(),
      kind: "deck",
      cols: 3,
      rows: 0,
      show_stats: true,
      show_now_playing: false,
      show_volume: false,
      stats_flex: 1,
      nowplay_flex: 1,
      volume_flex: 1,
      row_flex: [],
      tiles: []
    });
    editingScreensaver = false;
    editingMedia = false;
    activeTabIdx = LAY.tabs.length - 1;
    selectedTileIdx = -1;
    renderAll();
  };
  strip.appendChild(add);

  if (!editingScreensaver && !editingMedia && activeTabIdx > 0) {
    const ren = document.createElement("button");
    ren.className = "sm";
    ren.textContent = "Rename";
    ren.onclick = () => {
      const t = curTab();
      const n = prompt("Rename tab:", t.name);
      if (n && n.trim()) { t.name = n.trim(); renderTabs(); renderGrid(); }
    };
    strip.appendChild(ren);

    const ml = document.createElement("button");
    ml.className = "sm";
    ml.textContent = "◀";
    ml.onclick = () => {
      if (activeTabIdx <= 1) return;
      const tmp = LAY.tabs[activeTabIdx - 1];
      LAY.tabs[activeTabIdx - 1] = LAY.tabs[activeTabIdx];
      LAY.tabs[activeTabIdx] = tmp;
      activeTabIdx--;
      renderTabs();
      renderGrid();
    };
    strip.appendChild(ml);

    const mr = document.createElement("button");
    mr.className = "sm";
    mr.textContent = "▶";
    mr.onclick = () => {
      if (activeTabIdx >= LAY.tabs.length - 1) return;
      const tmp = LAY.tabs[activeTabIdx + 1];
      LAY.tabs[activeTabIdx + 1] = LAY.tabs[activeTabIdx];
      LAY.tabs[activeTabIdx] = tmp;
      activeTabIdx++;
      renderTabs();
      renderGrid();
    };
    strip.appendChild(mr);
  }
}

function renderTabOpts() {
  const box = document.getElementById("tab_opts");
  if (editingMedia) {
    box.innerHTML = `<span style="color:#94a3b8;font-size:12px;">Built-in <b style="color:#f8fafc;">Media</b> tab &mdash; automatically shows a vertically scrollable list of every active media player on your PC.</span>`;
    return;
  }
  if (editingScreensaver) {
    const sv = LAY.screensaver;
    box.innerHTML = `
      <div class="orient-seg" role="group" aria-label="Clock Style">
        <div class="orient-thumb" style="${sv.style === "analog" ? "transform:translateX(100%);" : ""}"></div>
        <div class="orient-opt ${sv.style !== "analog" ? "active" : ""}" onclick="LAY.screensaver.style='digital'; renderTabOpts(); renderGrid();">Digital</div>
        <div class="orient-opt ${sv.style === "analog" ? "active" : ""}" onclick="LAY.screensaver.style='analog'; renderTabOpts(); renderGrid();">Analog</div>
      </div>
      <label><input type="checkbox" ${sv.hour24 ? "checked" : ""} onchange="LAY.screensaver.hour24=this.checked; applyLivePreview();"> 24-Hour</label>
      <label><input type="checkbox" ${sv.show_seconds ? "checked" : ""} onchange="LAY.screensaver.show_seconds=this.checked; applyLivePreview();"> Show Seconds</label>
      <label><input type="checkbox" ${sv.show_widgets ? "checked" : ""} onchange="LAY.screensaver.show_widgets=this.checked; renderGrid();"> Weather &amp; Temps</label>
      <label><input type="checkbox" ${sv.show_player ? "checked" : ""} onchange="LAY.screensaver.show_player=this.checked; renderGrid();"> Mini Player</label>
      <label><input type="checkbox" ${sv.show_clock_tab ? "checked" : ""} onchange="LAY.screensaver.show_clock_tab=this.checked; renderGrid();"> Clock Tab on Tablet</label>
      <label>Idle Saver:
        <select style="width:auto;" onchange="LAY.screensaver.idle_timeout=parseInt(this.value)||0;">
          ${[0,1,2,5,10,15,30].map(m => `<option value="${m}" ${(sv.idle_timeout ?? 5)===m ? "selected" : ""}>${m===0 ? "Off" : m+"m"}</option>`).join("")}
        </select>
      </label>
      <label><input type="checkbox" ${sv.idle_dim !== false ? "checked" : ""} onchange="LAY.screensaver.idle_dim=this.checked;"> Dim on Idle</label>
      <label>Offline Sleep:
        <select style="width:auto;" onchange="LAY.screensaver.offline_sleep_min=parseInt(this.value)||0;">
          ${[0,5,10,15,30].map(m => `<option value="${m}" ${(sv.offline_sleep_min ?? 10)===m ? "selected" : ""}>${m===0 ? "Off" : m+"m"}</option>`).join("")}
        </select>
      </label>
    `;
    return;
  }
  const t = curTab();
  box.innerHTML = `
    <label>Cols:
      <input type="number" min="2" max="6" value="${t.cols || 3}" onchange="curTab().cols=Math.max(2,Math.min(6,parseInt(this.value)||3)); renderGrid();">
    </label>
    <label>Rows (0=Auto):
      <input type="number" min="0" max="6" value="${t.rows || 0}" onchange="curTab().rows=Math.max(0,Math.min(6,parseInt(this.value)||0)); renderGrid();">
    </label>
    <label>Spacing(px):
      <input type="number" min="2" max="24" value="${LAY.spacing ?? 8}" onchange="LAY.spacing=Math.max(2,Math.min(24,parseInt(this.value)||8)); renderGrid();">
    </label>
    <label>Radius(px):
      <input type="number" min="4" max="28" value="${LAY.radius ?? 16}" onchange="LAY.radius=Math.max(4,Math.min(28,parseInt(this.value)||16)); renderGrid();">
    </label>
    <label><input type="checkbox" ${t.show_stats ? "checked" : ""} onchange="curTab().show_stats=this.checked; renderGrid();"> Top Temps</label>
    <label><input type="checkbox" ${t.show_now_playing ? "checked" : ""} onchange="curTab().show_now_playing=this.checked; renderGrid();"> Now Playing</label>
    <label><input type="checkbox" ${t.show_volume ? "checked" : ""} onchange="curTab().show_volume=this.checked; renderGrid();"> Volume Slider</label>
  `;
}

let devW = 1024;
let devH = 600;
let LAY = null;
let activeDeviceId = "";
let lastConnectedDevices = [];

function cloneLayout(src) {
  return JSON.parse(JSON.stringify({
    spacing: src.spacing ?? 8,
    radius: src.radius ?? 16,
    wave_bg: src.wave_bg !== false,
    screensaver: src.screensaver || { style: "digital", hour24: true, show_seconds: false, show_widgets: true, show_player: true, show_clock_tab: true, idle_timeout: 5, idle_dim: true, offline_sleep_min: 10 },
    tabs: src.tabs || []
  }));
}

function selectDevice(devId) {
  activeDeviceId = devId || "";
  if (!activeDeviceId) {
    LAY = CFG;
    const first = lastConnectedDevices[0];
    if (first && first.w && first.h) {
      devW = Math.max(320, Math.min(2560, parseInt(first.w, 10) || 1024));
      devH = Math.max(320, Math.min(2560, parseInt(first.h, 10) || 600));
    } else {
      devW = 1024; devH = 600;
    }
  } else {
    if (!CFG.devices) CFG.devices = {};
    const live = lastConnectedDevices.find(d => d.id === activeDeviceId);
    let dev = CFG.devices[activeDeviceId];
    if (!dev && live) {
      dev = { id: live.id, name: live.name, w: live.w, h: live.h, ip: live.ip, app: live.app, custom: false, layout: null };
      CFG.devices[activeDeviceId] = dev;
    }
    if (!dev) { selectDevice(""); return; }
    if (!dev.custom || !dev.layout) {
      dev.layout = cloneLayout(CFG);
      dev.custom = true;
    }
    LAY = dev.layout;
    devW = Math.max(320, Math.min(2560, parseInt((live && live.w) || dev.w, 10) || 1024));
    devH = Math.max(320, Math.min(2560, parseInt((live && live.h) || dev.h, 10) || 600));
  }
  if (activeTabIdx >= (LAY.tabs || []).length) activeTabIdx = 0;
  selectedTileIdx = -1;
  document.getElementById("ed_wave_bg").checked = (LAY.wave_bg !== false);
  renderConnectedDevices();
  renderAll();
}

function renameSelectedDevice() {
  if (!activeDeviceId || !CFG.devices || !CFG.devices[activeDeviceId]) return;
  const dev = CFG.devices[activeDeviceId];
  const nm = prompt("Device name:", dev.name || "Device");
  if (nm && nm.trim()) {
    dev.name = nm.trim().slice(0, 40);
    const live = lastConnectedDevices.find(d => d.id === activeDeviceId);
    if (live) live.name = dev.name;
    renderConnectedDevices();
  }
}

function resetDeviceToDefault() {
  if (!activeDeviceId || !CFG.devices || !CFG.devices[activeDeviceId]) return;
  if (!confirm("Reset this device to inherit the Default layout?")) return;
  CFG.devices[activeDeviceId].custom = false;
  CFG.devices[activeDeviceId].layout = null;
  selectDevice("");
}

async function removeSelectedDevice() {
  if (!activeDeviceId) return;
  if (!confirm("Remove this saved device profile?")) return;
  await fetch("/api/devices/delete", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({id: activeDeviceId})
  });
  if (CFG.devices) delete CFG.devices[activeDeviceId];
  lastConnectedDevices = lastConnectedDevices.filter(d => d.id !== activeDeviceId);
  selectDevice("");
}

function renderConnectedDevices() {
  const box = document.getElementById("conn_list");
  if (!box) return;
  const defAct = (!activeDeviceId) ? " active" : "";
  let html = `<button type="button" class="conn-chip${defAct}" onclick="selectDevice('')">Default</button>`;
  lastConnectedDevices.forEach(d => {
    const act = (d.id === activeDeviceId) ? " active" : "";
    const dotCls = d.online ? "conn-dot" : "conn-dot off";
    const savedDev = CFG && CFG.devices && CFG.devices[d.id];
    const isCust = (savedDev ? savedDev.custom : d.custom);
    const dispName = (savedDev && savedDev.name) ? savedDev.name : d.name;
    const badge = isCust ? " *" : "";
    html += `<button type="button" class="conn-chip${act}" onclick="selectDevice('${d.id.replace(/'/g, "\\'")}')" title="${d.ip} • ${d.online ? 'Online' : 'Offline'}${isCust ? ' • Custom layout' : ' • Using Default'}"><span class="${dotCls}"></span>${dispName}${badge} (${d.w}&times;${d.h})</button>`;
  });
  box.innerHTML = html;
  const hasSel = !!activeDeviceId;
  const selDev = hasSel && CFG && CFG.devices && CFG.devices[activeDeviceId];
  document.getElementById("btn_dev_rename").style.display = hasSel ? "inline-block" : "none";
  document.getElementById("btn_dev_reset").style.display = (selDev && selDev.custom) ? "inline-block" : "none";
  const liveSel = hasSel && lastConnectedDevices.find(d => d.id === activeDeviceId);
  document.getElementById("btn_dev_del").style.display = (hasSel && (!liveSel || !liveSel.online)) ? "inline-block" : "none";
}

async function pollConnectedDevices(initial) {
  try {
    const r = await fetch("/api/devices?t=" + Date.now());
    if (r.ok) {
      const d = await r.json();
      lastConnectedDevices = d.devices || [];
      if (!CFG.devices) CFG.devices = {};
      lastConnectedDevices.forEach(dv => {
        if (!CFG.devices[dv.id]) {
          CFG.devices[dv.id] = { id: dv.id, name: dv.name, w: dv.w, h: dv.h, ip: dv.ip, app: dv.app, custom: false, layout: null };
        } else {
          CFG.devices[dv.id].w = dv.w;
          CFG.devices[dv.id].h = dv.h;
          CFG.devices[dv.id].ip = dv.ip;
          CFG.devices[dv.id].app = dv.app;
        }
      });
      if (initial && !activeDeviceId && lastConnectedDevices.length) {
        devW = Math.max(320, Math.min(2560, parseInt(lastConnectedDevices[0].w, 10) || 1024));
        devH = Math.max(320, Math.min(2560, parseInt(lastConnectedDevices[0].h, 10) || 600));
        fitTabletPreview();
      } else if (activeDeviceId) {
        const hit = lastConnectedDevices.find(x => x.id === activeDeviceId);
        if (hit && (hit.w !== devW || hit.h !== devH)) {
          devW = Math.max(320, Math.min(2560, parseInt(hit.w, 10) || devW));
          devH = Math.max(320, Math.min(2560, parseInt(hit.h, 10) || devH));
          fitTabletPreview();
        }
      }
      renderConnectedDevices();
    }
  } catch (e) {}
}

function fitTabletPreview() {
  const stage = document.getElementById("tablet_stage");
  const slot = document.getElementById("tablet_bezel_slot");
  const bezel = document.getElementById("tablet_bezel");
  const screen = document.getElementById("tablet_screen");
  const gutter = document.getElementById("row_flex_gutter");
  const col = document.getElementById("row_flex_col");
  if (!stage || !bezel || !screen) return;
  screen.style.width = devW + "px";
  screen.style.height = devH + "px";
  screen.classList.toggle("compact-h", devH < 520);
  screen.classList.toggle("compact-w", devW < 480);
  screen.classList.toggle("large-scr", devW >= 1200 && devH >= 760);
  const bw = devW + 34;
  const bh = devH + 34;
  bezel.style.width = bw + "px";
  bezel.style.height = bh + "px";
  const gutterVisible = !editingScreensaver && !editingMedia;
  const gutterW = gutterVisible ? 148 : 0;
  const sw = Math.max(100, stage.clientWidth - gutterW - 16);
  const sh = Math.max(100, stage.clientHeight - 16);
  const sc = Math.min(1.0, sw / bw, sh / bh);
  if (slot) {
    slot.style.width = Math.round(bw * sc) + "px";
    slot.style.height = Math.round(bh * sc) + "px";
  }
  bezel.style.transform = `scale(${sc.toFixed(3)})`;
  if (gutter && col && gutterVisible) {
    gutter.style.height = Math.round(bh * sc) + "px";
    gutter.style.paddingTop = Math.round(23 * sc) + "px";
    col.style.height = Math.round((devH - 12) * 0.89 * sc) + "px";
    col.style.gap = Math.max(2, Math.round((LAY.spacing ?? 8) * sc)) + "px";
  }
  document.getElementById("dev_scale_lbl").textContent = `${devW}×${devH} (${Math.round(sc * 100)}%)`;
  const npEd = document.getElementById("ed_np_card");
  if (npEd) {
    const ch = npEd.clientHeight;
    npEd.classList.toggle("np_tight", ch > 0 && ch < 215 && ch >= 165);
    npEd.classList.toggle("np_ultra", ch > 0 && ch < 165);
  }
}

window.addEventListener("resize", fitTabletPreview);

function getFlex(v) {
  const n = parseInt(v, 10);
  if (isNaN(n) || n < 1) return 1;
  return n > 8 ? 8 : n;
}

function changeRowFlex(target, delta, rowCount) {
  const t = curTab();
  if (target === "stats") {
    t.stats_flex = Math.max(1, Math.min(8, getFlex(t.stats_flex) + delta));
  } else if (target === "nowplay") {
    t.nowplay_flex = Math.max(1, Math.min(8, getFlex(t.nowplay_flex) + delta));
  } else if (target === "volume") {
    t.volume_flex = Math.max(1, Math.min(8, getFlex(t.volume_flex) + delta));
  } else {
    const r = target;
    if (!Array.isArray(t.row_flex)) t.row_flex = [];
    const need = Math.max(rowCount || 0, r + 1);
    while (t.row_flex.length < need) t.row_flex.push(1);
    t.row_flex[r] = Math.max(1, Math.min(8, getFlex(t.row_flex[r]) + delta));
  }
  renderGrid();
}

function renderRowFlexBar(rowCount) {
  const col = document.getElementById("row_flex_col");
  const t = curTab();
  if (!col) return;
  col.innerHTML = "";
  const items = [];
  if (t.show_stats) items.push(["Temps", "stats", getFlex(t.stats_flex)]);
  if (t.show_now_playing) items.push(["Media", "nowplay", getFlex(t.nowplay_flex)]);
  if (t.show_volume) items.push(["Volume", "volume", getFlex(t.volume_flex)]);
  for (let r = 0; r < rowCount; r++) {
    items.push([`Row ${r + 1}`, r, getFlex(t.row_flex && t.row_flex[r])]);
  }
  items.forEach(([lbl, key, val]) => {
    const slot = document.createElement("div");
    slot.className = "rf-slot";
    slot.style.flex = `${val} 1 0`;
    const pill = document.createElement("div");
    pill.className = "rf-pill";
    const s = document.createElement("span");
    s.className = "rf-lbl";
    s.textContent = lbl;
    const btns = document.createElement("div");
    btns.className = "rf-btns";
    const bMinus = document.createElement("button");
    bMinus.textContent = "-";
    bMinus.disabled = val <= 1;
    bMinus.onclick = () => changeRowFlex(key, -1, rowCount);
    const vSpan = document.createElement("b");
    vSpan.textContent = String(val);
    const bPlus = document.createElement("button");
    bPlus.textContent = "+";
    bPlus.disabled = val >= 8;
    bPlus.onclick = () => changeRowFlex(key, 1, rowCount);
    btns.appendChild(bMinus);
    btns.appendChild(vSpan);
    btns.appendChild(bPlus);
    pill.appendChild(s);
    pill.appendChild(btns);
    slot.appendChild(pill);
    col.appendChild(slot);
  });
}

function renderGrid() {
  const t = curTab();
  const main = document.getElementById("tablet_main");
  const nav = document.getElementById("tablet_nav_tabs");
  const banners = document.getElementById("preview_banners");
  const grid = document.getElementById("grid_preview");
  const addBtn = document.getElementById("btn_add_tile");
  const gutter = document.getElementById("row_flex_gutter");
  if (addBtn) {
    const hideAdd = editingScreensaver || editingMedia;
    addBtn.style.visibility = hideAdd ? "hidden" : "visible";
    addBtn.disabled = hideAdd;
  }
  const sp = LAY.spacing ?? 8;
  const rad = LAY.radius ?? 16;

  main.style.gap = `${sp}px`;
  banners.style.gap = `${sp}px`;
  banners.innerHTML = "";
  grid.innerHTML = "";
  nav.innerHTML = "";

  if (LAY.screensaver && LAY.screensaver.show_clock_tab) {
    const cBtn = document.createElement("div");
    cBtn.className = "tablet-tab" + (editingScreensaver ? " active" : "");
    cBtn.textContent = "Clock";
    cBtn.onclick = () => { editingScreensaver = true; editingMedia = false; selectedTileIdx = -1; renderAll(); };
    nav.appendChild(cBtn);
  }
  LAY.tabs.forEach((tb, idx) => {
    const tabBtn = document.createElement("div");
    tabBtn.className = "tablet-tab" + (!editingScreensaver && !editingMedia && idx === activeTabIdx ? " active" : "");
    tabBtn.textContent = tb.name;
    tabBtn.onclick = () => { editingScreensaver = false; editingMedia = false; activeTabIdx = idx; selectedTileIdx = -1; renderAll(); };
    nav.appendChild(tabBtn);
    if (idx === 0) {
      const mBtn = document.createElement("div");
      mBtn.className = "tablet-tab" + (editingMedia ? " active" : "");
      mBtn.textContent = "Media";
      mBtn.onclick = () => { editingScreensaver = false; editingMedia = true; selectedTileIdx = -1; renderAll(); };
      nav.appendChild(mBtn);
    }
  });

  if (editingMedia) {
    if (gutter) gutter.style.display = "none";
    banners.style.display = "flex";
    banners.style.flex = "1";
    banners.innerHTML = `<div class="mh-preview" id="ed_mh_list"></div>`;
    grid.style.display = "none";
    fitTabletPreview();
    applyLivePreview();
    return;
  }

  if (editingScreensaver) {
    const sv = LAY.screensaver;
    if (gutter) gutter.style.display = "none";
    banners.style.display = "flex";
    banners.style.flex = "1";
    const isAna = sv.style === "analog";
    const analogSvg = `
      <svg viewBox="0 0 200 200" style="width:170px;height:170px;display:block;margin:0 auto 6px auto;">
        <circle cx="100" cy="100" r="92" fill="#141622" stroke="#2c3148" stroke-width="4"/>
        <line x1="100" y1="14" x2="100" y2="24" stroke="#64748b" stroke-width="3" stroke-linecap="round"/>
        <line x1="100" y1="176" x2="100" y2="186" stroke="#64748b" stroke-width="3" stroke-linecap="round"/>
        <line x1="14" y1="100" x2="24" y2="100" stroke="#64748b" stroke-width="3" stroke-linecap="round"/>
        <line x1="176" y1="100" x2="186" y2="100" stroke="#64748b" stroke-width="3" stroke-linecap="round"/>
        <line id="ed_ana_hr" x1="100" y1="100" x2="100" y2="52" stroke="#f8fafc" stroke-width="6" stroke-linecap="round"/>
        <line id="ed_ana_min" x1="100" y1="100" x2="100" y2="30" stroke="#cbd5e1" stroke-width="4" stroke-linecap="round"/>
        <line id="ed_ana_sec" x1="100" y1="108" x2="100" y2="24" stroke="#6366f1" stroke-width="2" stroke-linecap="round"/>
        <circle cx="100" cy="100" r="5" fill="#6366f1"/>
      </svg>`;
    const widgetsHtml = sv.show_widgets ? `
      <div id="ed_clk_weather" style="font-size:16px;color:#38bdf8;margin-top:6px;">--</div>
      <div id="ed_clk_temps" style="margin-top:12px;padding:6px 16px;border-radius:18px;background:#181c28;border:1px solid #283044;font-size:14px;color:#cbd5e1;">CPU --&deg;C &bull; GPU --&deg;C &bull; VRAM --&deg;C</div>
    ` : "";
    const playerHtml = sv.show_player ? `
      <div class="banner-clockplay" style="flex:0 0 24%;border-radius:${rad}px;">
        <div class="np-left"><div><div id="ed_clk_song" style="font-weight:700;font-size:17px;">Nothing Playing</div><div id="ed_clk_artist" style="font-size:12px;color:#94a3b8;"></div></div></div>
        <div class="np-ctrls"><div class="np-btn prim" id="ed_clk_pp">▶</div></div>
      </div>` : "";
    banners.innerHTML = `
      <div style="flex:1;background:rgba(14,14,18,0.70);border:1px solid #1e1e28;border-radius:${rad}px;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:18px;">
        ${isAna ? analogSvg : '<div id="ed_clk_time" style="font-size:72px;font-weight:700;color:#f8fafc;">22:05</div>'}
        <div id="ed_clk_date" style="font-size:18px;color:#94a3b8;margin-top:4px;">Mon, Dec 28 2026</div>
        ${widgetsHtml}
      </div>
      ${playerHtml}
    `;
    grid.style.display = "none";
    fitTabletPreview();
    applyLivePreview();
    return;
  }

  if (gutter) gutter.style.display = "flex";
  banners.style.display = "contents";
  grid.style.display = "grid";

  const fStats = t.show_stats ? getFlex(t.stats_flex) : 0;
  const fNow = t.show_now_playing ? getFlex(t.nowplay_flex) : 0;
  const fVol = t.show_volume ? getFlex(t.volume_flex) : 0;

  if (t.show_stats) {
    banners.innerHTML += `
      <div class="banner-stats" style="flex:${fStats} 1 0;gap:${sp}px;">
        <div class="stat-mock" style="border-radius:${rad}px;"><span class="lbl">CPU Temp</span><span class="val" id="ed_cpu_val">--°C</span><span class="sub" id="ed_cpu_sub">--% | --W</span></div>
        <div class="stat-mock" style="border-radius:${rad}px;"><span class="lbl">GPU Temp</span><span class="val" id="ed_gpu_val" style="color:#4ade80;">--°C</span><span class="sub" id="ed_gpu_sub">--% | --W</span></div>
        <div class="stat-mock" style="border-radius:${rad}px;"><span class="lbl">VRAM Temp</span><span class="val" id="ed_vram_val" style="color:#fbbf24;">--°C</span><span class="sub" id="ed_vram_sub">RAM --%</span></div>
      </div>`;
  }
  if (t.show_now_playing) {
    banners.innerHTML += `
      <div class="banner-nowplay" id="ed_np_card" style="flex:${fNow} 1 0;border-radius:${rad}px;">
        <div class="np-src-bar" id="ed_np_sources" style="display:none;"></div>
        <div class="np-top">
          <div class="np-art" id="ed_np_art"><img id="ed_np_thumb" style="display:none;"></div>
          <div style="min-width:0;"><div id="ed_np_song" style="font-weight:700;font-size:16px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">Nothing Playing</div><div id="ed_np_artist" style="font-size:12px;color:#cbd5e1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;"></div></div>
        </div>
        <div class="np-prog-row">
          <span class="np-time" id="ed_np_cur">0:00</span>
          <div class="np-prog"><div class="np-prog-fill" id="ed_np_prog"></div><div class="np-prog-thumb" id="ed_np_thumb"></div></div>
          <span class="np-time r" id="ed_np_dur">0:00</span>
        </div>
        <div class="np-stage">
          <div class="np-ctrls">
            <div class="np-btn" style="border-radius:${rad}px;">◀◀</div>
            <div class="np-btn seek" style="border-radius:${rad}px;">-5s</div>
            <div class="np-btn prim" id="ed_np_pp" style="border-radius:${rad}px;">▶</div>
            <div class="np-btn seek" style="border-radius:${rad}px;">+5s</div>
            <div class="np-btn" style="border-radius:${rad}px;">▶▶</div>
          </div>
        </div>
        <div class="np-appvol" id="ed_np_appvol" style="display:flex;opacity:0.45;">
          <div class="np-av-mute" id="ed_av_mute">🔊</div>
          <div class="np-av-track">
            <div class="np-av-bars" id="ed_av_bars"></div>
            <div class="np-av-pct" id="ed_av_pct">App Vol</div>
          </div>
        </div>
      </div>`;
  }
  if (t.show_volume) {
    let barsHtml = "";
    const N = 24;
    for (let i = 0; i < N; i++) {
      const l = (i * (100 / N) + 0.5).toFixed(2);
      const w = ((100 / N) - 1.0).toFixed(2);
      const h = (14 + (i / (N - 1)) * 86).toFixed(1);
      barsHtml += `<div class="ed-vol-bar${i < 12 ? " on" : ""}" style="left:${l}%;width:${w}%;height:${h}%;"></div>`;
    }
    banners.innerHTML += `
      <div class="banner-volume" style="flex:${fVol} 1 0;border-radius:${rad}px;">
        <div class="ed-vol-mute" id="ed_vol_mute">🔊</div>
        <div class="ed-vol-track">
          <div class="ed-vol-bars" id="ed_vol_bars">${barsHtml}</div>
          <div class="ed-vol-pct" id="ed_vol_pct">50%</div>
        </div>
      </div>`;
  }

  const cols = t.cols || 3;
  const minCells = (t.rows && t.rows > 0) ? (t.rows * cols) : 0;
  const total = Math.max(t.tiles.length, minCells);
  const rowCount = total > 0 ? Math.ceil(total / cols) : 0;
  const tileFlexes = [];
  for (let r = 0; r < rowCount; r++) {
    tileFlexes.push(getFlex(t.row_flex && t.row_flex[r]));
  }
  const sumTileFlex = tileFlexes.reduce((a, b) => a + b, 0);
  grid.style.display = rowCount > 0 ? "grid" : "none";
  grid.style.flex = `${Math.max(1, sumTileFlex)} 1 0`;
  grid.style.gridTemplateColumns = `repeat(${cols}, 1fr)`;
  grid.style.gridTemplateRows = tileFlexes.map(f => `${f}fr`).join(" ");
  grid.style.gap = `${sp}px`;
  renderRowFlexBar(rowCount);

  for (let idx = 0; idx < total; idx++) {
    if (idx >= t.tiles.length) {
      const empty = document.createElement("div");
      empty.className = "tile-card spacer";
      empty.style.borderRadius = `${rad}px`;
      empty.textContent = "";
      grid.appendChild(empty);
      continue;
    }
    const tile = t.tiles[idx];
    const card = document.createElement("div");
    card.className = "tile-card" + (idx === selectedTileIdx ? " selected" : "") + (tile.type === "spacer" ? " spacer" : "");
    card.style.borderRadius = `${rad}px`;
    card.style.borderColor = tile.color || "#334155";
    card.style.background = hexTint(tile.color);
    card.draggable = true;

    card.ondragstart = () => { dragIdx = idx; };
    card.ondragover = (e) => { e.preventDefault(); };
    card.ondrop = (e) => {
      e.preventDefault();
      if (dragIdx === -1 || dragIdx === idx) return;
      const moved = t.tiles.splice(dragIdx, 1)[0];
      t.tiles.splice(idx, 0, moved);
      selectedTileIdx = idx;
      dragIdx = -1;
      renderGrid();
      renderInspector();
    };
    card.onclick = () => { selectedTileIdx = idx; renderGrid(); renderInspector(); };

    const badge = document.createElement("span");
    badge.className = "tile-badge";
    badge.textContent = tile.type;
    card.appendChild(badge);

    const moves = document.createElement("div");
    moves.className = "tile-moves";
    const bL = document.createElement("button");
    bL.textContent = "◀";
    bL.onclick = (e) => { e.stopPropagation(); moveTile(idx, -1); };
    const bR = document.createElement("button");
    bR.textContent = "▶";
    bR.onclick = (e) => { e.stopPropagation(); moveTile(idx, 1); };
    moves.appendChild(bL);
    moves.appendChild(bR);
    card.appendChild(moves);

    if (tile.type === "app" && tile.has_icon && tile.icon_id) {
      const im = document.createElement("img");
      im.src = `/app_icon/${tile.icon_id}`;
      card.appendChild(im);
    }

    const lbl = document.createElement("div");
    lbl.className = "tile-lbl";
    lbl.textContent = tile.type === "spacer" ? "(Empty)" : (tile.label || "Tile");
    card.appendChild(lbl);

    grid.appendChild(card);
  }
  fitTabletPreview();
  applyLivePreview();
}

let LIVE = null;

function tempColor(base, valStr) {
  const n = parseFloat(valStr);
  if (!isNaN(n)) {
    if (n >= 83) return "#f87171";
    if (n >= 70) return "#fbbf24";
  }
  return base;
}

function applyLivePreview() {
  const now = new Date();
  const sv = (LAY && LAY.screensaver) || { style: "digital", hour24: true, show_seconds: false };
  const h = now.getHours();
  const mins = now.getMinutes();
  const sec = now.getSeconds();
  const ct = document.getElementById("ed_clk_time");
  const cd = document.getElementById("ed_clk_date");
  if (ct) {
    if (sv.hour24 === false) {
      const ampm = h >= 12 ? "PM" : "AM";
      const h12 = (h % 12) || 12;
      ct.textContent = `${h12}:${String(mins).padStart(2, "0")}${sv.show_seconds ? ":" + String(sec).padStart(2, "0") : ""} ${ampm}`;
    } else {
      ct.textContent = `${String(h).padStart(2, "0")}:${String(mins).padStart(2, "0")}${sv.show_seconds ? ":" + String(sec).padStart(2, "0") : ""}`;
    }
  }
  if (cd) {
    const days = ["Sun","Mon","Tue","Wed","Thu","Fri","Sat"];
    const mons = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
    cd.textContent = `${days[now.getDay()]}, ${mons[now.getMonth()]} ${now.getDate()} ${now.getFullYear()}`;
  }
  const hrEl = document.getElementById("ed_ana_hr");
  const minEl = document.getElementById("ed_ana_min");
  const secEl = document.getElementById("ed_ana_sec");
  if (hrEl && minEl && secEl) {
    hrEl.setAttribute("transform", `rotate(${(((h % 12) + mins / 60) * 30).toFixed(1)} 100 100)`);
    minEl.setAttribute("transform", `rotate(${((mins + sec / 60) * 6).toFixed(1)} 100 100)`);
    secEl.setAttribute("transform", `rotate(${(sec * 6).toFixed(1)} 100 100)`);
    secEl.style.display = sv.show_seconds ? "" : "none";
  }
  if (!LIVE) return;

  const s = LIVE.stats;
  if (s) {
    const cv = document.getElementById("ed_cpu_val");
    const cs = document.getElementById("ed_cpu_sub");
    if (cv) { cv.textContent = `${s.cpu.temp}°C`; cv.style.color = tempColor("#38bdf8", s.cpu.temp); }
    if (cs) cs.textContent = `${s.cpu.load}% | ${s.cpu.power}W`;

    const gv = document.getElementById("ed_gpu_val");
    const gs = document.getElementById("ed_gpu_sub");
    if (gv) { gv.textContent = `${s.gpu.temp}°C`; gv.style.color = tempColor("#4ade80", s.gpu.temp); }
    if (gs) gs.textContent = `${s.gpu.load}% | ${s.gpu.power}W`;

    const vv = document.getElementById("ed_vram_val");
    const vs = document.getElementById("ed_vram_sub");
    if (vv) { vv.textContent = `${s.vram.temp}°C`; vv.style.color = tempColor("#fbbf24", s.vram.temp); }
    if (vs) vs.textContent = `RAM ${s.ram.load}% (${s.ram.used_gb}G)`;

    const ctm = document.getElementById("ed_clk_temps");
    if (ctm) ctm.textContent = `CPU ${s.cpu.temp}°C  •  GPU ${s.gpu.temp}°C  •  VRAM ${s.vram.temp}°C`;
  }

  const cw = document.getElementById("ed_clk_weather");
  if (cw && LIVE.weather && LIVE.weather.text) cw.textContent = LIVE.weather.text;

  const m = LIVE.media;
  if (m) {
    const accent = m.accent || "#6366f1";
    const card = document.getElementById("ed_np_card");
    const thumb = document.getElementById("ed_np_thumb");
    const song = document.getElementById("ed_np_song");
    const art = document.getElementById("ed_np_artist");
    const pp = document.getElementById("ed_np_pp");
    const prog = document.getElementById("ed_np_prog");

    const srcBar = document.getElementById("ed_np_sources");
    if (srcBar) {
      const ss = m.sessions || [];
      if (!ss.length) {
        srcBar.style.display = "none";
        srcBar.innerHTML = "";
      } else {
        srcBar.style.display = "block";
        const inline = ss.slice(0, 3);
        const extra = ss.length > 3 ? (ss.length - 3) : 0;
        srcBar.innerHTML = `<div class="np-src-seg">` +
          inline.map(s => `<div class="np-src-opt${s.id === m.session_id ? " active" : ""}"><span class="np-src-dot${s.playing ? " play" : ""}"></span>${escAttr(s.name || "Media")}</div>`).join("") +
          (extra > 0 ? `<div class="np-src-more">+${extra} ▾</div>` : "") +
          `</div>`;
      }
    }
    if (card) card.style.borderColor = accent;
    if (song) song.textContent = m.title || "Nothing Playing";
    if (art) art.textContent = m.artist || "";
    if (pp) {
      pp.textContent = m.playing ? "❚❚" : "▶";
      pp.style.background = accent;
      pp.style.borderColor = accent;
    }
    if (prog) {
      prog.style.background = accent;
      const pct = (m.dur > 0) ? Math.min(100, Math.max(0, (m.pos / m.dur) * 100)) : 0;
      prog.style.width = pct.toFixed(1) + "%";
      const th = document.getElementById("ed_np_thumb");
      if (th) { th.style.left = pct.toFixed(1) + "%"; th.style.display = (m.dur > 0) ? "block" : "none"; }
    }
    const fmtEd = (sec) => { const s = Math.max(0, Math.floor(sec || 0)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
    const ec = document.getElementById("ed_np_cur");
    const ed = document.getElementById("ed_np_dur");
    if (ec) ec.textContent = fmtEd(m.pos);
    if (ed) ed.textContent = fmtEd(m.dur);

    const avBox = document.getElementById("ed_np_appvol");
    if (avBox) {
      const av = m.app_vol;
      avBox.style.display = "flex";
      avBox.style.opacity = (av && av.proc) ? "1" : "0.45";
      const lvl = (av && av.proc) ? Math.max(0, Math.min(100, Math.round(av.level || 0))) : 100;
      const muted = !!(av && av.muted);
      const am = document.getElementById("ed_av_mute");
      const ab = document.getElementById("ed_av_bars");
      const ap = document.getElementById("ed_av_pct");
      if (am) { am.classList.toggle("muted", muted); am.textContent = muted ? "🔇" : "🔊"; }
      if (ap) ap.textContent = (av && av.proc) ? (muted ? `Muted (${lvl}%)` : `${lvl}%`) : "App Vol";
      if (ab) {
        const N = 20;
        const activeCount = (lvl <= 0) ? 0 : Math.max(1, Math.round((lvl / 100) * N));
        let h = "";
        for (let i = 0; i < N; i++) {
          const l = (i * (100 / N) + 0.6).toFixed(2);
          const w = ((100 / N) - 1.2).toFixed(2);
          const ht = (18 + (i / (N - 1)) * 82).toFixed(1);
          const cls = (i < activeCount) ? (muted ? "np-av-bar on muted" : "np-av-bar on") : "np-av-bar";
          h += `<div class="${cls}" style="left:${l}%;width:${w}%;height:${ht}%;"></div>`;
        }
        ab.innerHTML = h;
      }
    }
    if (thumb) {
      if (m.has_thumb) {
        const want = `/thumb?v=${m.thumb_rev}`;
        if (thumb.getAttribute("data-src") !== want) {
          thumb.setAttribute("data-src", want);
          thumb.src = want;
        }
        thumb.style.display = "block";
      } else {
        thumb.style.display = "none";
      }
    }

    const csng = document.getElementById("ed_clk_song");
    const cart = document.getElementById("ed_clk_artist");
    const cpp = document.getElementById("ed_clk_pp");
    if (csng) csng.textContent = m.title || "Nothing Playing";
    if (cart) cart.textContent = m.artist || "";
    if (cpp) cpp.textContent = m.playing ? "❚❚" : "▶";

    const mhList = document.getElementById("ed_mh_list");
    if (mhList) {
      const rad = LAY.radius ?? 16;
      const list = m.all_sessions || [];
      if (!list.length) {
        mhList.innerHTML = `<div class="banner-nowplay" style="flex:1;border-radius:${rad}px;align-items:center;justify-content:center;color:#94a3b8;font-weight:700;">No active media players on PC</div>`;
      } else {
        const fmtEd2 = (sec) => { const s = Math.max(0, Math.floor(sec || 0)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
        mhList.innerHTML = list.map(s => {
          const acc = s.accent || "#6366f1";
          const pct = (s.dur > 0) ? Math.min(100, Math.max(0, (s.pos / s.dur) * 100)) : 0;
          const av = s.app_vol;
          const avLvl = av ? Math.max(0, Math.min(100, Math.round(av.level || 0))) : 100;
          const avMuted = !!(av && av.muted);
          let bars = "";
          for (let b = 0; b < 20; b++) {
            const act = (avLvl <= 0) ? 0 : Math.max(1, Math.round((avLvl / 100) * 20));
            const cls = (b < act) ? (avMuted ? "np-av-bar on muted" : "np-av-bar on") : "np-av-bar";
            bars += `<div class="${cls}" style="left:${(b*5+0.6).toFixed(2)}%;width:3.8%;height:${(18+(b/19)*82).toFixed(1)}%;"></div>`;
          }
          return `<div class="banner-nowplay" style="flex:0 0 auto;border-radius:${rad}px;border-color:${acc};">
            <div style="margin-bottom:6px;"><span class="np-src-pill active" style="display:inline-flex;"><span class="np-src-dot${s.playing ? " play" : ""}"></span>${escAttr(s.name || "Media")}</span></div>
            <div class="np-top">
              <div class="np-art">${s.has_thumb ? `<img src="/thumb?sid=${encodeURIComponent(s.id)}&v=${s.thumb_rev}">` : ""}</div>
              <div style="min-width:0;"><div style="font-weight:700;font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escAttr(s.title || "Nothing Playing")}</div><div style="font-size:12px;color:#cbd5e1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escAttr(s.artist || "")}</div></div>
            </div>
            <div class="np-prog-row"><span class="np-time">${fmtEd2(s.pos)}</span><div class="np-prog"><div class="np-prog-fill" style="width:${pct.toFixed(1)}%;background:${acc};"></div></div><span class="np-time r">${fmtEd2(s.dur)}</span></div>
            <div class="np-stage" style="flex:1;min-height:0;"><div class="np-ctrls" style="height:100%;"><div class="np-btn" style="border-radius:${rad}px;">◀◀</div><div class="np-btn seek" style="border-radius:${rad}px;">-5s</div><div class="np-btn prim" style="border-radius:${rad}px;background:${acc};border-color:${acc};">${s.playing ? "❚❚" : "▶"}</div><div class="np-btn seek" style="border-radius:${rad}px;">+5s</div><div class="np-btn" style="border-radius:${rad}px;">▶▶</div></div></div>
            ${av && av.proc ? `<div class="np-appvol"><div class="np-av-mute${avMuted ? " muted" : ""}">${avMuted ? "🔇" : "🔊"}</div><div class="np-av-track"><div class="np-av-bars">${bars}</div><div class="np-av-pct">${avMuted ? `Muted (${avLvl}%)` : `${avLvl}%`}</div></div></div>` : ""}
          </div>`;
        }).join("");
      }
    }
  }

  const v = LIVE.volume;
  if (v) {
    const lvl = Math.max(0, Math.min(100, Math.round(v.level || 0)));
    const muted = !!v.muted;
    const vm = document.getElementById("ed_vol_mute");
    const vb = document.getElementById("ed_vol_bars");
    const vp = document.getElementById("ed_vol_pct");
    if (vm) { vm.classList.toggle("muted", muted); vm.textContent = muted ? "🔇" : "🔊"; }
    if (vb) {
      const bars = vb.children;
      const activeCount = (lvl <= 0) ? 0 : Math.max(1, Math.round((lvl / 100) * bars.length));
      for (let i = 0; i < bars.length; i++) {
        bars[i].classList.toggle("on", i < activeCount);
        bars[i].classList.toggle("muted", muted && i < activeCount);
      }
    }
    if (vp) vp.textContent = muted ? `Muted (${lvl}%)` : `${lvl}%`;
  }
}

async function pollLivePreview() {
  try {
    if (!document.hidden) {
      const res = await fetch("/status?t=" + Date.now());
      if (res.ok) {
        LIVE = await res.json();
        applyLivePreview();
      }
    }
  } catch (e) {}
  setTimeout(pollLivePreview, 1000);
}

const edTargetWave = new Array(32).fill(0);
const edCurWave = new Array(32).fill(0);
let edWavePhase = 0;

function drawEdSineLayer(ctx, w, h, freq, phase, ampScale, bandOffset, bandSpan, strokeCol, lineW, alpha, fillAlpha) {
  const N = 64;
  const cy = h * 0.5;
  const pts = [];
  for (let i = 0; i <= N; i++) {
    const t = i / N;
    const bi = Math.min(31, bandOffset + Math.floor(t * bandSpan));
    const localAmp = edCurWave[bi] / 100;
    const env = Math.pow(Math.sin(t * Math.PI), 0.65);
    const amp = h * ampScale * env * (0.25 + localAmp * 1.15);
    pts.push({ x: t * w, y: cy + Math.sin(t * Math.PI * 2 * freq + phase) * amp });
  }
  if (fillAlpha > 0) {
    ctx.beginPath();
    ctx.moveTo(0, cy);
    for (let f = 0; f < pts.length; f++) ctx.lineTo(pts[f].x, pts[f].y);
    ctx.lineTo(w, cy);
    ctx.closePath();
    ctx.globalAlpha = fillAlpha;
    ctx.fillStyle = strokeCol;
    ctx.fill();
  }
  ctx.beginPath();
  ctx.moveTo(pts[0].x, pts[0].y);
  for (let i = 0; i < pts.length - 1; i++) {
    const mx = (pts[i].x + pts[i + 1].x) * 0.5;
    const my = (pts[i].y + pts[i + 1].y) * 0.5;
    ctx.quadraticCurveTo(pts[i].x, pts[i].y, mx, my);
  }
  ctx.lineTo(pts[N].x, pts[N].y);
  ctx.globalAlpha = alpha;
  ctx.strokeStyle = strokeCol;
  ctx.lineWidth = lineW;
  ctx.stroke();
}

function clearEditorWave() {
  edTargetWave.fill(0);
  edCurWave.fill(0);
  const cv = document.getElementById("ed_wave_cv");
  if (cv && cv.width > 0 && cv.height > 0) {
    cv.getContext("2d").clearRect(0, 0, cv.width, cv.height);
  }
}

function drawEditorWave() {
  const cv = document.getElementById("ed_wave_cv");
  const waveOn = !LAY || LAY.wave_bg !== false;
  const isPlay = waveOn && !!(LIVE && LIVE.media && LIVE.media.playing);
  const accent = (LIVE && LIVE.media && LIVE.media.accent) || "#6366f1";
  if (!waveOn) {
    if (cv && cv.width > 0 && cv.height > 0) cv.getContext("2d").clearRect(0, 0, cv.width, cv.height);
    requestAnimationFrame(drawEditorWave);
    return;
  }
  if (cv && !document.hidden) {
    const w = cv.clientWidth || 0;
    const h = cv.clientHeight || 0;
    if (w > 0 && h > 0) {
      if (cv.width !== w || cv.height !== h) {
        cv.width = w;
        cv.height = h;
      }
      const ctx = cv.getContext("2d");
      ctx.clearRect(0, 0, w, h);
      let anyActive = false;
      for (let i = 0; i < 32; i++) {
        const tgt = isPlay ? edTargetWave[i] : 0;
        const k = (tgt > edCurWave[i]) ? 0.55 : 0.25;
        edCurWave[i] += (tgt - edCurWave[i]) * k;
        if (edCurWave[i] > 0.5) anyActive = true;
      }
      if (anyActive || isPlay) {
        let bass = 0, mid = 0, treb = 0;
        for (let b = 0; b < 8; b++) bass += edCurWave[b];
        for (let m = 8; m < 20; m++) mid += edCurWave[m];
        for (let tr = 20; tr < 32; tr++) treb += edCurWave[tr];
        bass /= 8; mid /= 12; treb /= 12;
        edWavePhase += 0.06 + (bass + mid) * 0.0012;

        drawEdSineLayer(ctx, w, h, 2.2, -edWavePhase, 0.44 * (0.2 + bass / 100), 0, 12, accent, 3.5, 0.75, 0.14);
        drawEdSineLayer(ctx, w, h, 3.8, edWavePhase * 1.35, 0.34 * (0.2 + (mid * 0.8 + bass * 0.35) / 100), 8, 14, "#38bdf8", 2.4, 0.62, 0);
        drawEdSineLayer(ctx, w, h, 6.2, -edWavePhase * 2.1, 0.25 * (0.15 + (treb * 0.9 + mid * 0.3) / 100), 18, 14, "#ffffff", 1.5, 0.50, 0);
        ctx.globalAlpha = 1.0;
      }
    }
  }
  requestAnimationFrame(drawEditorWave);
}

async function pollAudioPreview() {
  try {
    const waveOn = !LAY || LAY.wave_bg !== false;
    const isPlay = waveOn && !!(LIVE && LIVE.media && LIVE.media.playing);
    if (isPlay && !document.hidden) {
      const res = await fetch("/audio?t=" + Date.now());
      if (res.ok) {
        const d = await res.json();
        const arr = d && d.b;
        if (Array.isArray(arr) && arr.length === 32) {
          for (let i = 0; i < 32; i++) edTargetWave[i] = Math.max(0, Math.min(100, arr[i] || 0));
        }
      }
    } else {
      edTargetWave.fill(0);
    }
  } catch (e) {}
  setTimeout(pollAudioPreview, 35);
}

function moveTile(idx, dir) {
  const tiles = curTab().tiles;
  const n = idx + dir;
  if (n < 0 || n >= tiles.length) return;
  const tmp = tiles[n];
  tiles[n] = tiles[idx];
  tiles[idx] = tmp;
  selectedTileIdx = n;
  renderGrid();
  renderInspector();
}

function addTile() {
  const t = curTab();
  t.tiles.push({
    id: "t_" + Date.now() + "_" + Math.floor(Math.random() * 1000),
    type: "app",
    label: "New App",
    target: "",
    args: "",
    proc: "",
    icon_id: "",
    has_icon: false,
    color: "#6366f1",
    confirm: false
  });
  selectedTileIdx = t.tiles.length - 1;
  renderGrid();
  renderInspector();
}

function renderInspector() {
  const body = document.getElementById("insp_body");
  if (editingMedia) {
    body.innerHTML = `<div style="color:#94a3b8;line-height:1.5;">You are viewing the built-in <b style="color:#f8fafc;">Media</b> tab.<br><br>It cannot be deleted and automatically shows a vertically scrollable card for every active media app on your PC (with independent playback, seeker, and per-app volume controls).</div>`;
    return;
  }
  if (editingScreensaver) {
    body.innerHTML = `<div style="color:#94a3b8;line-height:1.5;">You are editing the <b style="color:#f8fafc;">Clock</b>.<br><br>It appears automatically when the PC disconnects (using the tablet's own clock), or when you tap the <b>Clock</b> tab on the tablet.<br><br>Use the options above the preview to switch between <b>Digital</b> and <b>Analog</b> styles, then click <b>Save &amp; Sync</b>.</div>`;
    return;
  }
  const t = curTab();
  if (selectedTileIdx < 0 || selectedTileIdx >= t.tiles.length) {
    body.innerHTML = `<div style="color:#64748b;">Select a tile in the grid to customize it.</div>`;
    return;
  }
  const tile = t.tiles[selectedTileIdx];
  let html = `
    <div class="field">
      <label>Tile Type</label>
      <select id="in_type" onchange="changeTileType(this.value)">
        <option value="app" ${tile.type==="app"?"selected":""}>PC App</option>
        <option value="hotkey" ${tile.type==="hotkey"?"selected":""}>Hotkey / Shortcut</option>
        <option value="key" ${tile.type==="key"?"selected":""}>Media / Volume Key</option>
        <option value="system" ${tile.type==="system"?"selected":""}>System Action</option>
        <option value="pomo" ${tile.type==="pomo"?"selected":""}>Pomodoro Timer</option>
        <option value="pomo_reset" ${tile.type==="pomo_reset"?"selected":""}>Pomodoro Reset</option>
        <option value="scene" ${tile.type==="scene"?"selected":""}>Launch All Apps in Tab (Scene)</option>
        <option value="spacer" ${tile.type==="spacer"?"selected":""}>Empty Spacer</option>
      </select>
    </div>
    <div class="field">
      <label>Label</label>
      <input type="text" id="in_lbl" value="${escAttr(tile.label || "")}" oninput="curTile().label=this.value; renderGrid();">
    </div>
    <div class="field">
      <label>Accent Color</label>
      <input type="color" value="${tile.color || "#6366f1"}" oninput="curTile().color=this.value; renderGrid();">
    </div>
    <div class="field">
      <label style="display:flex;align-items:center;gap:8px;cursor:pointer;">
        <input type="checkbox" ${tile.confirm?"checked":""} onchange="curTile().confirm=this.checked;"> Require 2-Tap Confirmation
      </label>
    </div>
  `;

  if (tile.type === "app") {
    html += `
      <div class="field">
        <label>Pick Installed PC App (Most Used First)</label>
        <input type="text" id="app_q" placeholder="Filter PC apps..." oninput="renderAppChoices()">
        <div class="app-list" id="app_choices"></div>
      </div>
      <div class="field">
        <label>Or Custom .exe / Command</label>
        <div class="input-row">
          <input type="text" id="in_target" value="${escAttr(tile.target || "")}" oninput="curTile().target=this.value;" placeholder="C:\\Path\\To\\App.exe">
          <button class="sm primary" id="btn_browse_exe" onclick="browseExeForTile()" style="white-space:nowrap;">Browse .exe...</button>
        </div>
      </div>
      <div class="field">
        <label>Arguments (optional)</label>
        <input type="text" value="${escAttr(tile.args || "")}" oninput="curTile().args=this.value;">
      </div>
      <div class="field">
        <label>Process Name for Focus (optional, e.g. chrome.exe)</label>
        <input type="text" value="${escAttr(tile.proc || "")}" oninput="curTile().proc=this.value;">
      </div>
    `;
  } else if (tile.type === "hotkey") {
    html += `
      <div class="field">
        <label>Preset Hotkey</label>
        <select onchange="applyHotkeyPreset(this.value)">
          ${HOTKEY_PRESETS.map(([k, n]) => `<option value="${k}" ${(tile.cmd||"")===k?"selected":""}>${n}</option>`).join("")}
        </select>
      </div>
      <div class="field">
        <label>Custom Hotkey (e.g. Ctrl+Alt+S, Win+Shift+S)</label>
        <input type="text" id="in_keys" value="${escAttr(tile.keys || "")}" oninput="curTile().keys=this.value; curTile().cmd='';">
      </div>
    `;
  } else if (tile.type === "key") {
    html += `
      <div class="field">
        <label>Media / Volume Key</label>
        <select onchange="curTile().cmd=this.value;">
          ${KEY_PRESETS.map(([k, n]) => `<option value="${k}" ${(tile.cmd||"")===k?"selected":""}>${n}</option>`).join("")}
        </select>
      </div>
    `;
  } else if (tile.type === "system") {
    html += `
      <div class="field">
        <label>System Action</label>
        <select onchange="curTile().cmd=this.value;">
          ${SYS_PRESETS.map(([k, n]) => `<option value="${k}" ${(tile.cmd||"")===k?"selected":""}>${n}</option>`).join("")}
        </select>
      </div>
    `;
  } else if (tile.type === "scene") {
    html += `
      <div class="field">
        <label>Target Tab to Launch</label>
        <select onchange="curTile().tab_id=this.value;">
          ${LAY.tabs.filter(x => x.kind !== "clock").map(x => `<option value="${x.id}" ${(tile.tab_id||"")===x.id?"selected":""}>${x.name}</option>`).join("")}
        </select>
      </div>
    `;
  }

  html += `<button class="danger" style="width:100%;margin-top:8px;" onclick="deleteTile()">Delete Tile</button>`;
  body.innerHTML = html;
  if (tile.type === "app") renderAppChoices();
}

function curTile() { return curTab().tiles[selectedTileIdx]; }
function escAttr(s) { return String(s).replace(/&/g,"&amp;").replace(/"/g,"&quot;").replace(/</g,"&lt;"); }

function changeTileType(t) {
  const tile = curTile();
  tile.type = t;
  if (t === "key" && !tile.cmd) tile.cmd = "play_pause";
  if (t === "system" && !tile.cmd) tile.cmd = "lock";
  if (t === "hotkey" && !tile.cmd && !tile.keys) tile.cmd = "snip";
  if (t === "scene" && !tile.tab_id) tile.tab_id = LAY.tabs[0].id;
  if (t === "pomo") tile.label = tile.label || "Pomodoro";
  if (t === "pomo_reset") tile.label = tile.label || "Reset Timer";
  renderGrid();
  renderInspector();
}

function applyHotkeyPreset(k) {
  const tile = curTile();
  tile.cmd = k;
  if (k) {
    tile.keys = "";
    tile.icon = k;
  }
}

function renderAppChoices() {
  const q = (document.getElementById("app_q").value || "").toLowerCase();
  const box = document.getElementById("app_choices");
  box.innerHTML = "";
  APPS.forEach(a => {
    if (q && a.label.toLowerCase().indexOf(q) === -1) return;
    const row = document.createElement("div");
    row.className = "app-row";
    row.onclick = () => {
      const tile = curTile();
      tile.label = a.label;
      tile.target = a.target;
      tile.args = a.args || "";
      tile.proc = a.proc || "";
      tile.icon_id = a.icon_id || "";
      tile.has_icon = !!a.has_icon;
      tile.color = a.color || "#6366f1";
      renderGrid();
      renderInspector();
    };
    if (a.has_icon && a.icon_id) {
      const im = document.createElement("img");
      im.src = `/app_icon/${a.icon_id}`;
      row.appendChild(im);
    }
    const sp = document.createElement("span");
    sp.textContent = a.label;
    row.appendChild(sp);
    if (a.badge) {
      const bd = document.createElement("span");
      bd.className = "app-badge";
      bd.textContent = a.badge;
      row.appendChild(bd);
    }
    box.appendChild(row);
  });
}

async function browseExeForTile() {
  const btn = document.getElementById("btn_browse_exe");
  if (btn) { btn.disabled = true; btn.textContent = "Opening..."; }
  try {
    const res = await fetch("/api/browse_exe", { method: "POST" });
    const d = await res.json();
    if (d && d.ok) {
      const tile = curTile();
      tile.target = d.target || "";
      tile.args = d.args || "";
      tile.proc = d.proc || "";
      tile.label = d.label || tile.label;
      tile.icon_id = d.icon_id || "";
      tile.has_icon = !!d.has_icon;
      tile.color = d.color || tile.color || "#6366f1";
      renderGrid();
      renderInspector();
      toast("Selected " + tile.label);
    }
  } catch (e) {
    toast("Browse failed", true);
  } finally {
    const b2 = document.getElementById("btn_browse_exe");
    if (b2) { b2.disabled = false; b2.textContent = "Browse .exe..."; }
  }
}

function deleteTile() {
  curTab().tiles.splice(selectedTileIdx, 1);
  selectedTileIdx = -1;
  renderGrid();
  renderInspector();
}

async function saveConfig() {
  const rawIps = document.getElementById("net_ips").value.split(",").map(s => s.trim()).filter(Boolean);
  CFG.allowed_ips = rawIps.length ? rawIps : ["127.0.0.1"];
  CFG.allow_lan = document.getElementById("net_lan").checked;
  CFG.auto_update = document.getElementById("net_autoupdate").checked;

  const res = await fetch("/api/config", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(CFG)
  });
  const d = await res.json();
  if (d.ok) {
    CFG = d.config;
    if (activeDeviceId && CFG.devices && CFG.devices[activeDeviceId] && CFG.devices[activeDeviceId].custom && CFG.devices[activeDeviceId].layout) {
      LAY = CFG.devices[activeDeviceId].layout;
    } else {
      activeDeviceId = "";
      LAY = CFG;
    }
    renderConnectedDevices();
    renderAll();
    toast("Saved & Synced to Tablet!");
  } else {
    toast(d.error || "Save failed", true);
  }
}

async function resetConfig() {
  if (!confirm("Reset all tabs and tiles back to the default layout?")) return;
  const res = await fetch("/api/reset_config", {method: "POST"});
  const d = await res.json();
  if (d.ok) {
    CFG = d.config;
    activeDeviceId = "";
    LAY = CFG;
    activeTabIdx = 0;
    selectedTileIdx = -1;
    document.getElementById("net_ips").value = (CFG.allowed_ips || []).join(", ");
    document.getElementById("net_lan").checked = !!CFG.allow_lan;
    document.getElementById("net_autoupdate").checked = (CFG.auto_update !== false);
    document.getElementById("ed_wave_bg").checked = (LAY.wave_bg !== false);
    renderConnectedDevices();
    renderAll();
    toast("Reset to Default!");
  }
}

let pendingDownloadUrl = "";

async function checkForUpdates() {
  const btn = document.getElementById("btn_chk_upd");
  if (btn) { btn.disabled = true; btn.textContent = "Checking..."; }
  try {
    const res = await fetch("/api/update/check?t=" + Date.now());
    const d = await res.json();
    if (!d.ok) {
      toast(d.error || "Update check failed", true);
    } else if (d.has_update) {
      pendingDownloadUrl = d.download_url || "";
      document.getElementById("upd_msg").textContent = `Update available: v${d.latest} (${d.channel}) — current v${d.current}`;
      document.getElementById("upd_banner").classList.add("open");
    } else {
      document.getElementById("upd_banner").classList.remove("open");
      toast(`Up to date (v${d.current} • ${d.channel})`);
    }
  } catch (e) {
    toast("Update check failed", true);
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "Check Updates"; }
  }
}

async function applyUpdateNow() {
  if (!pendingDownloadUrl) return;
  const btn = document.getElementById("btn_apply_upd");
  if (btn) { btn.disabled = true; btn.textContent = "Updating..."; }
  try {
    const res = await fetch("/api/update/apply", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({download_url: pendingDownloadUrl})
    });
    const d = await res.json();
    if (d.ok) {
      toast("Downloading update & restarting StartDeck...");
      setTimeout(() => location.reload(), 6000);
    } else {
      toast(d.error || "Update failed", true);
      if (btn) { btn.disabled = false; btn.textContent = "Update & Restart"; }
    }
  } catch (e) {
    toast("Update failed", true);
    if (btn) { btn.disabled = false; btn.textContent = "Update & Restart"; }
  }
}

init();
</script>
</body>
</html>
"""
