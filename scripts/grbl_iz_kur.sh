#!/bin/bash
# GRBL 1.1h'nin kendi gcode.c / motion_control.c'sinden "grbl_iz" aracını derler (Linux, gcc, git; ~5 sn).
# Araç G-code dosyasını GRBL yazılımıyla yürütür, planlayıcıya giden her hareketi stderr'e yazar.
# Kullanım: scripts/grbl_iz_kur.sh [hedef dizin]   (varsayılan /usr/local/bin). GRBL kaynağı GPLv3; depoya alınmaz.
set -euo pipefail
HEDEF="${1:-/usr/local/bin}"
KAYNAK="$(cd "$(dirname "$0")/../tests/reference/grbl_iz" && pwd)/iz.c"
IS="$(mktemp -d)"
trap 'rm -rf "$IS"' EXIT
git clone -q https://github.com/gnea/grbl "$IS/grbl"
git -C "$IS/grbl" checkout -q bfb67f0c7963fe3ce4aaf8a97f9009ea5a8db36e
git clone -q https://github.com/grbl/grbl-sim "$IS/grbl/grbl/grbl-sim"
git -C "$IS/grbl/grbl/grbl-sim" checkout -q 9bdd1654c7eb6cacf03e35340b38c962bcebe013
cd "$IS/grbl/grbl/grbl-sim"
cp "$KAYNAK" iz.c
SAR=""
for f in plan_buffer_line spindle_sync mc_dwell protocol_buffer_synchronize protocol_auto_cycle_start \
         protocol_execute_realtime system_set_exec_state_flag report_status_message report_feedback_message; do
  SAR="$SAR -Wl,--wrap=$f"
done
C=""
for f in protocol planner settings print nuts_bolts stepper gcode spindle_control motion_control limits \
         coolant_control probe system jog report; do C="$C ../$f.c"; done
gcc -w -g -O1 -fcommon -DF_CPU=16000000 -include config.h -I. -DPLAT_LINUX iz.c $C \
  avr/interrupt.c avr/pgmspace.c avr/io.c avr/eeprom.c grbl_eeprom_extensions.c system_declares.c \
  $SAR -Wl,--allow-multiple-definition -lm -o grbl_iz
mkdir -p "$HEDEF"
cp grbl_iz "$HEDEF/grbl_iz"
echo "grbl_iz hazır: $HEDEF/grbl_iz"
