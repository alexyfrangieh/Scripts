#!/usr/bin/env bash
# Mandelbrot — colored, interactive, fast-ish Bash + AWK renderer
# Controls:
#   q       quit
#   z       toggle auto-zoom (on by default)
#   + / -   zoom in / out
#   ← →     pan left/right
#   ↑ ↓     pan up/down
#   [ / ]   dec/inc max iterations
#   p       cycle palette mode (rainbow / grayscale / fire)
#   r       reset view
#   1..4    set zoom speed (1 slow … 4 fast)
# Env knobs:
#   WIDTH=120 HEIGHT=40  to fix size; otherwise uses terminal size
#   ASPECT=0.55          to tweak vertical stretch per your font

set -u

AWK="$(command -v mawk || command -v awk)"

# -------- terminal size -------------------------------------------------------
get_size() {
  COLS=${WIDTH:-$(tput cols)}
  ROWS=${HEIGHT:-$(tput lines)}
  (( COLS = COLS > 4 ? COLS-2 : COLS ))
  (( ROWS = ROWS > 3 ? ROWS-1 : ROWS ))
}
get_size

# -------- numeric helpers (float math via awk) --------------------------------
f_mul() { "$AWK" -v a="$1" -v b="$2" 'BEGIN{printf "%.15f", a*b}'; }
f_div() { "$AWK" -v a="$1" -v b="$2" 'BEGIN{printf "%.15f", a/b}'; }
f_add() { "$AWK" -v a="$1" -v b="$2" 'BEGIN{printf "%.15f", a+b}'; }
f_sub() { "$AWK" -v a="$1" -v b="$2" 'BEGIN{printf "%.15f", a-b}'; }
f_log() { "$AWK" -v a="$1"        'BEGIN{printf "%.15f", log(a)}'; }
f_min() { "$AWK" -v a="$1" -v b="$2" 'BEGIN{printf "%.0f", (a<b?a:b)}'; }

# -------- view state (Seahorse Valley, nice for zoom-ins) ---------------------
CX=${CX:--0.743643887037151}
CY=${CY:-0.13182590420533}
SPAN=${SPAN:-2.5}                 # complex-plane width
ASPECT=${ASPECT:-0.55}
MAXITER=${MAXITER:-80}
START_SPAN="$SPAN"

AUTOZOOM=1
ZOOM_FAC=0.985                    # per-frame zoom multiplier
PALETTE=0                         # 0=rainbow, 1=grayscale, 2=fire
HUE_SHIFT=0                       # animated palette shift

# -------- terminal setup/cleanup ---------------------------------------------
printf '\e[?1049h\e[?25l'         # alt screen + hide cursor
cleanup() {
  printf '\e[0m\e[?25h\e[?1049l'
}
trap cleanup EXIT INT

# -------- input handling ------------------------------------------------------
# Non-blocking, handles arrow escape sequences.
read_keys() {
  local k rest
  while IFS= read -rsn1 -t 0.0005 k; do
    if [[ "$k" == $'\e' ]]; then
      # Possibly an arrow key
      IFS= read -rsn2 -t 0.0005 rest || true
      case "$rest" in
        "[A") # up
          CY=$(f_add "$CY" "$(f_mul "$SPAN" "$(f_mul "$ASPECT" "0.08")")")
          ;;
        "[B") # down
          CY=$(f_sub "$CY" "$(f_mul "$SPAN" "$(f_mul "$ASPECT" "0.08")")")
          ;;
        "[C") # right
          CX=$(f_add "$CX" "$(f_mul "$SPAN" "0.08")")
          ;;
        "[D") # left
          CX=$(f_sub "$CX" "$(f_mul "$SPAN" "0.08")")
          ;;
      esac
    else
      case "$k" in
        q|Q) exit 0 ;;
        z|Z) AUTOZOOM=$((1-AUTOZOOM)) ;;
        "+") SPAN=$(f_mul "$SPAN" "0.85") ;;
        "-") SPAN=$(f_div "$SPAN" "0.85") ;;
        "[") MAXITER=$(( MAXITER>10 ? MAXITER-5 : 5 )) ;;
        "]") MAXITER=$(( MAXITER+5 )) ;;
        p|P) PALETTE=$(( (PALETTE+1) % 3 )) ;;
        r|R) CX=-0.743643887037151; CY=0.13182590420533; SPAN=2.5; MAXITER=80; AUTOZOOM=1; HUE_SHIFT=0; PALETTE=0 ;;
        1) ZOOM_FAC=0.992 ;;
        2) ZOOM_FAC=0.988 ;;
        3) ZOOM_FAC=0.985 ;;
        4) ZOOM_FAC=0.978 ;;
      esac
    fi
  done
}

# -------- main loop -----------------------------------------------------------
frame=0
last_size_check=0

while :; do
  # Poll keys
  read_keys

  # Auto-zoom in + adaptive iterations (more detail as we zoom)
  if (( AUTOZOOM )); then
    SPAN=$(f_mul "$SPAN" "$ZOOM_FAC")
    # adapt MAXITER with zoom depth (log of START_SPAN / SPAN)
    depth=$(f_div "$START_SPAN" "$SPAN")
    depth_log=$(f_log "$depth")
    add_iters=$("$AWK" -v d="$depth_log" 'BEGIN{printf "%d", 20*d}')
    MAXITER=$(( 80 + add_iters ))
    cap=$(f_min "$MAXITER" "1000"); MAXITER=$cap
  fi

  # Gentle palette motion
  HUE_SHIFT=$(( (HUE_SHIFT + 1) % 4096 ))

  # Occasionally recheck terminal size (cheap)
  if (( (frame - last_size_check) >= 30 )); then
    get_size
    last_size_check=$frame
  fi

  # Move cursor to home (no full clear)
  printf '\e[H'

  # Render one frame via AWK
  "$AWK" -v W="$COLS" -v H="$ROWS" \
         -v cx="$CX" -v cy="$CY" -v span="$SPAN" -v aspect="$ASPECT" \
         -v maxit="$MAXITER" -v pal="$PALETTE" -v shift="$HUE_SHIFT" '
    function bg256(c){return sprintf("\033[48;5;%dm", c)}
    function reset(){return "\033[0m"}

    function color_index(iter,    cyc, idx){
      # Map iterations -> 256-color palette index
      if (iter >= maxit) return 16; # interior = black
      cyc = 180; # cycle length for hue rotation
      # palette shift to make animation pleasant
      idx = (iter + shift) % cyc;

      if (pal == 1) {
        # grayscale band 232..255
        return 232 + int(idx * 24.0 / (cyc-1));
      } else if (pal == 2) {
        # "fire" band: dark reds (52) up to yellows (190~226)
        # blend two ramps
        if (idx < cyc/2) return 52 + int(idx * 36.0 / (cyc/2));
        return 88 + int((idx - cyc/2) * 46.0 / (cyc/2));
      } else {
        # rainbow-ish across color cube 16..231
        return 16 + int(idx * 215.0 / (cyc-1));
      }
    }

    BEGIN {
      # Bounds with aspect compensation
      xmin = cx - span/2.0; xmax = cx + span/2.0;
      ymin = cy - (span*aspect)/2.0; ymax = cy + (span*aspect)/2.0;

      # Precompute screen->complex maps
      for (x=0; x<W; x++) CR[x] = xmin + (x/(W-1.0))*(xmax-xmin);
      for (y=0; y<H; y++) CI[y] = ymax - (y/(H-1.0))*(ymax-ymin);

      for (y=0; y<H; y++) {
        line = ""; lastc = -1;
        ci = CI[y];
        for (x=0; x<W; x++) {
          cr = CR[x];
          zr=0.0; zi=0.0; iter=0;

          # Mandelbrot iteration
          while ((zr*zr + zi*zi) <= 4.0 && iter < maxit) {
            tmp = zr*zr - zi*zi + cr;
            zi  = 2.0*zr*zi + ci;
            zr  = tmp;
            iter++;
          }

          c = color_index(iter);
          if (c != lastc) { line = line bg256(c); lastc = c; }
          line = line " ";   # draw a colored cell
        }
        print line reset();
      }
    }'

  ((frame++))
done
