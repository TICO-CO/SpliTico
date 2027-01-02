package dev.mcsplit.bridge;

import dev.splitscreen.Gamepad;
import java.io.File;
import java.io.FileInputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Properties;
import java.util.Set;

/**
 * Explicit device -> screen assignments from config/mcsplit-devices.properties.
 *
 * Values are device-agnostic: "keyboard", "controller:<sdl-guid>",
 * "controller:name:<name>", or "none". Controllers are resolved by stable SDL
 * GUID through the generated controller.<guid>=<SDL name> aliases, never by
 * Splitscreen's unstable id:sdl:N order.
 */
public final class DeviceAssignments {
    public static final int MAX_SCREENS = 4;
    public static final String FILE_NAME = "mcsplit-devices.properties";

    public enum Kind {
        KEYBOARD,
        CONTROLLER,
        NONE
    }

    public static final class Assignment {
        public Kind kind = Kind.NONE;
        public String raw = "none";
        public String guid;
        public String alias;
        public String controllerKey;
        public String resolvedName;

        public boolean isKeyboard() {
            return kind == Kind.KEYBOARD;
        }

        public boolean isController() {
            return kind == Kind.CONTROLLER && controllerKey != null;
        }

        public boolean isNone() {
            return kind == Kind.NONE;
        }

        public String describe() {
            if (kind == Kind.KEYBOARD) return "keyboard";
            if (kind == Kind.CONTROLLER) {
                String name = resolvedName != null ? resolvedName : alias != null ? alias : guid;
                return "controller:" + (name == null ? "?" : name);
            }
            return "none";
        }
    }

    private static String path;
    private static long mtime = Long.MIN_VALUE;
    private static String[] rawSlots = new String[MAX_SCREENS];
    private static final Map<String, String> aliases = new HashMap<String, String>();
    private static final Assignment[] slots = new Assignment[MAX_SCREENS];
    private static boolean loaded;

    static {
        for (int i = 0; i < MAX_SCREENS; i++) slots[i] = new Assignment();
    }

    private DeviceAssignments() {
    }

    public static synchronized void refresh(File gameDir) {
        if (gameDir == null) return;
        File file = new File(new File(gameDir, "config"), FILE_NAME);
        String p = file.getAbsolutePath();
        long m = file.isFile() ? file.lastModified() : -1L;
        if (loaded && p.equals(path) && m == mtime) return;
        path = p;
        mtime = m;
        loaded = true;
        rawSlots = new String[MAX_SCREENS];
        aliases.clear();
        if (!file.isFile()) return;
        Properties props = new Properties();
        try (InputStreamReader reader = new InputStreamReader(new FileInputStream(file), StandardCharsets.UTF_8)) {
            props.load(reader);
        } catch (Throwable t) {
            LegacySplitBridge.LOGGER.error("Failed to read {}", FILE_NAME, t);
        }
        for (String key : props.stringPropertyNames()) {
            String value = props.getProperty(key, "").trim();
            if (key.startsWith("screen")) {
                try {
                    int seat = Integer.parseInt(key.substring("screen".length())) - 1;
                    if (seat >= 0 && seat < MAX_SCREENS) rawSlots[seat] = value;
                } catch (NumberFormatException ignored) {
                }
            } else if (key.startsWith("controller.")) {
                aliases.put(key.substring("controller.".length()).toLowerCase(Locale.ROOT), value);
            }
        }
    }

    public static synchronized boolean configExists() {
        return path != null && new File(path).isFile();
    }

    public static synchronized void resolve(List<Gamepad.ControllerInfo> controllers, boolean preferLast) {
        boolean hasConfig = rawSlots[0] != null || rawSlots[1] != null || rawSlots[2] != null || rawSlots[3] != null;
        Set<String> usedKeys = new HashSet<String>();
        Set<String> usedNames = new HashSet<String>();
        boolean keyboardUsed = false;
        for (int seat = 0; seat < MAX_SCREENS; seat++) {
            Assignment a = new Assignment();
            String raw = rawSlots[seat];
            if (raw == null) {
                if (!hasConfig && seat == 0) raw = "keyboard";
                else raw = "none";
            }
            raw = raw.trim();
            a.raw = raw;
            String lower = raw.toLowerCase(Locale.ROOT);
            if (lower.isEmpty() || "none".equals(lower) || "unassigned".equals(lower)) {
                // Unassigned screen.
            } else if ("keyboard".equals(lower)) {
                if (keyboardUsed) {
                    LegacySplitBridge.LOGGER.warn("Keyboard is assigned to more than one screen; screen {} left unassigned", seat + 1);
                } else {
                    a.kind = Kind.KEYBOARD;
                    keyboardUsed = true;
                }
            } else if (raw.startsWith("controller:name:")) {
                a.alias = raw.substring("controller:name:".length()).trim();
                resolveController(a, controllers, preferLast, usedKeys, usedNames);
            } else if (raw.startsWith("controller:")) {
                String id = raw.substring("controller:".length()).trim();
                if (id.isEmpty()) {
                    // unassigned
                } else if (id.length() == 32 && id.matches("[0-9a-fA-F]+")) {
                    a.guid = id.toLowerCase(Locale.ROOT);
                    a.alias = aliases.get(a.guid);
                    resolveController(a, controllers, preferLast, usedKeys, usedNames);
                } else {
                    a.alias = id;
                    resolveController(a, controllers, preferLast, usedKeys, usedNames);
                }
            } else {
                LegacySplitBridge.LOGGER.warn("Unknown device assignment '{}' for screen {}; device ignored", raw, seat + 1);
            }
            slots[seat] = a;
        }
    }

    private static void resolveController(
            Assignment a,
            List<Gamepad.ControllerInfo> controllers,
            boolean preferLast,
            Set<String> usedKeys,
            Set<String> usedNames) {
        a.kind = Kind.CONTROLLER;
        Gamepad.ControllerInfo match = null;
        if (a.alias != null && !a.alias.isEmpty()) {
            for (int i = 0; i < controllers.size(); i++) {
                Gamepad.ControllerInfo info = controllers.get(i);
                if (info == null || info.name() == null || info.key() == null) continue;
                if (info.name().equalsIgnoreCase(a.alias)) {
                    match = info;
                    if (preferLast) break;
                    else break;
                }
            }
            if (preferLast && match != null) {
                for (int i = controllers.size() - 1; i >= 0; i--) {
                    Gamepad.ControllerInfo info = controllers.get(i);
                    if (info != null && info.name() != null && info.key() != null
                            && info.name().equalsIgnoreCase(a.alias)) {
                        match = info;
                        break;
                    }
                }
            }
        }
        if (match == null) {
            a.kind = Kind.NONE;
            a.controllerKey = null;
            return;
        }
        String lowerKey = match.key().toLowerCase(Locale.ROOT);
        String lowerName = match.name() == null ? "" : match.name().toLowerCase(Locale.ROOT);
        if (usedKeys.contains(lowerKey) || usedNames.contains(lowerName)) {
            LegacySplitBridge.LOGGER.warn("Controller {} is assigned to more than one screen; duplicate ignored", match.name());
            a.kind = Kind.NONE;
            a.controllerKey = null;
            return;
        }
        usedKeys.add(lowerKey);
        usedNames.add(lowerName);
        a.controllerKey = match.key();
        a.resolvedName = match.name();
    }

    public static synchronized Assignment get(int seat) {
        if (seat < 0 || seat >= MAX_SCREENS) return new Assignment();
        return slots[seat];
    }

    public static synchronized String summary() {
        StringBuilder out = new StringBuilder();
        for (int i = 0; i < MAX_SCREENS; i++) {
            if (i > 0) out.append(' ');
            out.append("screen").append(i + 1).append('=').append(slots[i].describe());
        }
        return out.toString();
    }
}
