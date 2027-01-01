#!/bin/sh
# v3: bind one replaceable custom shutter sound over the rarely used
# WPS Push stock slot. WPS Connect / WPS PBC stay completely stock.
S=/setting/sounds
T=/usr/share/avsystemsound
A="$S/custom_shutter.bin"
[ -f "$A" ] || A="$S/wps.bin"
/bin/mount -o bind "$A" "$T/Dslr_Emnt_WPS_Push.bin"
exit 0
