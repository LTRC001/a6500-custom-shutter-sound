#!/bin/sh
# Install v3 atomically on the camera. Never overwrite a mapped .so in place.
D=/data/local/tmp
S=/setting

for f in "$D/liba6500sound_hook_new.so" "$D/early_mount_new.sh" "$D/custom_shutter_new.bin"; do
    if [ ! -f "$f" ]; then
        echo "missing staged file: $f" >&2
        exit 1
    fi
done
mkdir -p "$S/sounds" || exit 1

if [ -f "$S/liba6500sound_hook.so" ]; then
    cp "$S/liba6500sound_hook.so" /tmp/liba6500sound_hook.old.so
fi
if [ -f "$S/early_mount.sh" ]; then
    cp "$S/early_mount.sh" /tmp/early_mount.old.sh
fi
if [ -f "$S/sounds/custom_shutter.bin" ]; then
    cp "$S/sounds/custom_shutter.bin" /tmp/custom_shutter.old.bin
fi

cp "$D/liba6500sound_hook_new.so" "$S/liba6500sound_hook.so.new" || exit 1
chmod 755 "$S/liba6500sound_hook.so.new" || exit 1
mv "$S/liba6500sound_hook.so.new" "$S/liba6500sound_hook.so" || exit 1

cp "$D/early_mount_new.sh" "$S/early_mount.new" || exit 1
chmod 755 "$S/early_mount.new" || exit 1
mv "$S/early_mount.new" "$S/early_mount.sh" || exit 1

cp "$D/custom_shutter_new.bin" "$S/sounds/custom_shutter.bin.new" || exit 1
chmod 644 "$S/sounds/custom_shutter.bin.new" || exit 1
mv "$S/sounds/custom_shutter.bin.new" "$S/sounds/custom_shutter.bin" || exit 1

sync
echo INSTALL_V3_OK
cat /proc/uptime
ls -l "$S/liba6500sound_hook.so" "$S/early_mount.sh" "$S/sounds/custom_shutter.bin"
