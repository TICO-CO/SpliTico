package dev.mcsplit.bridge;

import com.studiohartman.jamepad.ControllerState;
import dev.mcsplit.bridge.mixin.KeyBindingBridgeAccessor;
import dev.splitscreen.Characters;
import dev.splitscreen.Gamepad;
import dev.splitscreen.Splitscreen;
import dev.splitscreen.input.RawPad;
import net.minecraft.client.Minecraft;
import net.minecraft.client.entity.EntityPlayerSP;
import net.minecraft.client.gui.GuiScreen;
import net.minecraft.client.settings.GameSettings;
import net.minecraft.client.settings.KeyBinding;
import net.minecraft.util.MovementInput;
import net.minecraft.world.WorldSettings;
import net.minecraft.world.storage.WorldInfo;
import wily.legacy.client.LegacyOptions;
import wily.legacy.client.control.BindingState;
import wily.legacy.client.control.ControllerBinding;
import wily.legacy.client.control.ControllerManager;

import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import org.lwjgl.input.Keyboard;
import org.lwjgl.input.Mouse;

/**
 * Integration between Splitscreen Co-op's per-player pad state and Legacy4J's
 * per-player controller contexts. Legacy4J owns all controller/UI state per
 * player; this bridge never snapshots or swaps that state.
 */
public final class BridgeController {
    private static final int MAX_PLAYERS = 4;
    private static final boolean DEBUG_LOG = Boolean.getBoolean("mcsplit.testLog");
    private static final boolean[][] KEY_PRESSED = new boolean[MAX_PLAYERS][];
    private static final int[][] KEY_PRESS_TIME = new int[MAX_PLAYERS][];
    private static final String[] LAST_SCREEN = new String[MAX_PLAYERS];
    private static final long[] LAST_POS_LOG = new long[MAX_PLAYERS];
    private static final boolean[] LAST_START = new boolean[MAX_PLAYERS];
    private static final Map<String, Field> CS_FIELDS = new HashMap<>();
    private static String lastAssignmentSummary = "";
    private static final String[] LAST_LOGGED_DEVICE = new String[MAX_PLAYERS];

    private static Constructor<ControllerState> csCtor;
    private static Method processKeyBinds;
    private static Method gamepadJustPressed;
    private static boolean reflectionReady;
    private static boolean gamepadReflectionReady;
    private static Field gamepadAssignedField;
    private static Field gamepadOpenField;
    private static boolean debugJoinLogged;
    private static boolean testWorldAttempted;
    private static boolean testKeyboardChecked;
    private static boolean testMouseChecked;

    private BridgeController() {
    }

    public static boolean isInGameWorld() {
        Minecraft mc = Minecraft.getMinecraft();
        return mc != null && mc.player != null && mc.world != null;
    }

    public static boolean isSplitManaged() {
        return isInGameWorld();
    }
    public static boolean isKeyboardBlocked() {
        return isInGameWorld();
    }

    public static boolean isMouseBlocked() {
        return isInGameWorld();
    }


    public static boolean isBridgeActive() {
        Minecraft mc = Minecraft.getMinecraft();
        if (mc == null || mc.player == null || mc.world == null) {
            return false;
        }
        GuiScreen screen = mc.currentScreen;
        // Splitscreen's own join/character/controller-settings screens keep
        // using Splitscreen's pad handling so players can still configure pads.
        return screen == null || !screen.getClass().getName().startsWith("dev.splitscreen.");
    }

    public static boolean isSplitViewportActive() {
        Minecraft mc = Minecraft.getMinecraft();
        return mc != null && mc.player != null && Splitscreen.isActive();
    }

    public static int splitSafeAutoGuiScale(int displayWidth, int displayHeight) {
        int standardHeight = Math.round(displayHeight / 180.0F) * 180;
        boolean sd = LegacyOptions.getUIMode().isSD();
        int heightScale = Math.max(1, Math.round(standardHeight / (sd ? 240.0F : 360.0F)));
        int minLogicalWidth = sd ? 340 : 480;
        int widthScale = Math.max(1, displayWidth / minLogicalWidth);
        return Math.min(heightScale, widthScale);
    }

    /**
     * Called from ControllerManager.update() HEAD. Once Splitscreen has a
     * secondary player, Legacy4J must not poll its global Jamepad selection;
     * each player reads its own Splitscreen pad state instead.
     */
    public static boolean handleControllerUpdate() {
        if (!isInGameWorld()) {
            return false;
        }
        int player = Gamepad.currentPlayer();
        if (!isBridgeActive()) {
            ControllerManager.getInstance().updateSplitForPlayer(player, null, null, false);
            return true;
        }
        updateManager(player);
        return true;
    }

    /** Called for each viewport inside Splitscreen.runAs(), where currentPlayer is set. */
    public static void updateForContext(int player) {
        if (!Splitscreen.isActive()) return;
        if (player >= 0 && player < MAX_PLAYERS) {
            ControllerManager.getInstance().setActivePlayer(player);
        }
        if (isBridgeActive()) {
            forceDeviceAssignments();
            updateManager(player);
        } else {
            ControllerManager.getInstance().updateSplitForPlayer(player, null, null, false);
        }
    }

    public static void updateManager() {
        updateManager(DeviceAssignments.MAX_SCREENS > 0 ? Gamepad.currentPlayer() : 0);
    }

    public static void updateManager(int player) {
        try {
            if (player < 0 || player >= MAX_PLAYERS) player = 0;
            ControllerState state = currentState(player);
            String nowName = currentPadName(player);
            ControllerManager.getInstance().updateSplitForPlayer(player, state, nowName);
            if (DEBUG_LOG && player >= 0 && player < MAX_PLAYERS) {
                Minecraft mc = Minecraft.getMinecraft();
                GuiScreen screen = mc == null ? null : mc.currentScreen;
                String name = screen == null ? "null" : screen.getClass().getSimpleName();
                if (!name.equals(LAST_SCREEN[player])) {
                    LAST_SCREEN[player] = name;
                    LegacySplitBridge.LOGGER.info(
                            "[split-test] p={} screen={} controller={}",
                            player + 1, name, nowName);
                }
                long wall = System.currentTimeMillis();
                if (wall - LAST_POS_LOG[player] >= 200L) {
                    LAST_POS_LOG[player] = wall;
                    EntityPlayerSP sp = mc == null ? null : mc.player;
                    if (sp != null) {
                        LegacySplitBridge.LOGGER.info(
                                "[split-test] p={} tick pos=({},{},{}) yaw={} pitch={} move=({},{}) jump={} sneak={} raw=({},{})",
                                player + 1,
                                String.format(Locale.ROOT, "%.3f", sp.posX),
                                String.format(Locale.ROOT, "%.3f", sp.posY),
                                String.format(Locale.ROOT, "%.3f", sp.posZ),
                                String.format(Locale.ROOT, "%.2f", sp.rotationYaw),
                                String.format(Locale.ROOT, "%.2f", sp.rotationPitch),
                                sp.movementInput == null ? 0.0F : sp.movementInput.moveForward,
                                sp.movementInput == null ? 0.0F : sp.movementInput.moveStrafe,
                                sp.movementInput != null && sp.movementInput.jump,
                                sp.movementInput != null && sp.movementInput.sneak,
                                String.format(Locale.ROOT, "%.2f", state == null ? 0.0F : state.leftStickX),
                                String.format(Locale.ROOT, "%.2f", state == null ? 0.0F : state.leftStickY));
                    }
                }
            }
        } catch (Throwable t) {
            LegacySplitBridge.LOGGER.error("Legacy4J controller update failed in bridge", t);
        }
    }

    /** Called when Splitscreen loads a PlayerContext. */
    public static void enterContext(int index, Minecraft mc) {
        if (index < 0 || index >= MAX_PLAYERS) return;
        ControllerManager.getInstance().setActivePlayer(index);
        loadKeyState(index, mc);
    }

    /** Called before Splitscreen switches away from the active PlayerContext. */
    public static void saveKeyState(int index, Minecraft mc) {
        if (index < 0 || index >= MAX_PLAYERS || mc == null || mc.gameSettings == null) return;
        KeyBinding[] keys = mc.gameSettings.keyBindings;
        ensureKeyArrays(index, keys.length);
        for (int i = 0; i < keys.length; i++) {
            KeyBindingBridgeAccessor accessor = (KeyBindingBridgeAccessor) (Object) keys[i];
            KEY_PRESSED[index][i] = accessor.bridge$getPressed();
            KEY_PRESS_TIME[index][i] = accessor.bridge$getPressTime();
        }
    }

    public static void loadKeyState(int index, Minecraft mc) {
        if (index < 0 || index >= MAX_PLAYERS || mc == null || mc.gameSettings == null) return;
        KeyBinding[] keys = mc.gameSettings.keyBindings;
        ensureKeyArrays(index, keys.length);
        for (int i = 0; i < keys.length; i++) {
            KeyBindingBridgeAccessor accessor = (KeyBindingBridgeAccessor) (Object) keys[i];
            accessor.bridge$setPressed(KEY_PRESSED[index][i]);
            accessor.bridge$setPressTime(KEY_PRESS_TIME[index][i]);
        }
    }

    public static void resetPlayer(int index, Minecraft mc) {
        if (index < 0 || index >= MAX_PLAYERS) return;
        ControllerManager.getInstance().resetPlayer(index);
        LAST_START[index] = false;
        if (mc != null && mc.gameSettings != null && index > 0) {
            ensureKeyArrays(index, mc.gameSettings.keyBindings.length);
            java.util.Arrays.fill(KEY_PRESSED[index], false);
            java.util.Arrays.fill(KEY_PRESS_TIME[index], 0);
        }
    }

    public static void clearAllTransientState() {
        debugJoinLogged = false;
        testWorldAttempted = false;
        testKeyboardChecked = false;
        testMouseChecked = false;
        for (int i = 0; i < MAX_PLAYERS; i++) {
            LAST_SCREEN[i] = null;
            LAST_START[i] = false;
            LAST_LOGGED_DEVICE[i] = null;
        }
        for (int i = 1; i < MAX_PLAYERS; i++) {
            if (KEY_PRESSED[i] != null) java.util.Arrays.fill(KEY_PRESSED[i], false);
            if (KEY_PRESS_TIME[i] != null) java.util.Arrays.fill(KEY_PRESS_TIME[i], 0);
            ControllerManager.getInstance().resetPlayer(i);
        }
        ControllerManager.getInstance().setActivePlayer(0);
    }

    private static void ensureKeyArrays(int index, int length) {
        if (KEY_PRESSED[index] == null || KEY_PRESSED[index].length != length) {
            KEY_PRESSED[index] = new boolean[length];
            KEY_PRESS_TIME[index] = new int[length];
        }
    }

    /** Runs at client tick start, including the main menu, to keep pad identities stable. */
    public static void tickEarly(Minecraft mc) {
        if (mc == null) return;
        try {
            ControllerManager.setExternalMovement(true);
            ensureControllerBindings();
        } catch (Throwable t) {
            LegacySplitBridge.LOGGER.error("Failed to bind host controllers", t);
        }
        if (mc.world == null) maybeOpenTestWorld(mc);
    }

    private static void ensureControllerBindings() throws Exception {
        Minecraft mc = Minecraft.getMinecraft();
        if (mc != null) DeviceAssignments.refresh(mc.mcDataDir);
        ensureGamepadReflection();
        List<Gamepad.ControllerInfo> controllers = Gamepad.connected();
        DeviceAssignments.resolve(controllers, Boolean.getBoolean("mcsplit.testPreferLastPs3"));
        forceDeviceAssignments();
        String summary = DeviceAssignments.summary();
        if (!summary.equals(lastAssignmentSummary)) {
            lastAssignmentSummary = summary;
            LegacySplitBridge.LOGGER.info("Screen device assignment: {}", summary);
        }
    }

    /** Re-applies fixed screen assignments after Splitscreen refreshes its pads. */
    public static void forceDeviceAssignments() {
        try {
            ensureGamepadReflection();
            @SuppressWarnings("unchecked")
            Map<String, Object> open = (Map<String, Object>) gamepadOpenField.get(null);
            Object[] assigned = (Object[]) gamepadAssignedField.get(null);
            for (int seat = 0; seat < MAX_PLAYERS; seat++) {
                DeviceAssignments.Assignment assignment = DeviceAssignments.get(seat);
                Object device = null;
                if (assignment.isController()) {
                    for (Object candidate : open.values()) {
                        Method m = candidate.getClass().getDeclaredMethod("key");
                        m.setAccessible(true);
                        if (assignment.controllerKey.equals(m.invoke(candidate))) {
                            device = candidate;
                            break;
                        }
                    }
                }
                if (assigned[seat] != device) {
                    assigned[seat] = device;
                }
                String described = assignment.describe();
                if (!described.equals(LAST_LOGGED_DEVICE[seat])) {
                    LAST_LOGGED_DEVICE[seat] = described;
                    if (device != null) {
                        LegacySplitBridge.LOGGER.info(
                                "Bound screen {} to controller {} ({})",
                                seat + 1, assignment.controllerKey, described);
                    } else {
                        LegacySplitBridge.LOGGER.info(
                                "Screen {} uses {}", seat + 1, described);
                    }
                }
            }
        } catch (Throwable t) {
            LegacySplitBridge.LOGGER.error("Failed to force controller assignment", t);
        }
    }

    private static void maybeOpenTestWorld(Minecraft mc) {
        String raw = System.getProperty("mcsplit.testSave");
        if (raw == null || raw.isEmpty() || testWorldAttempted) return;
        if (mc.currentScreen == null) return;
        String folder = raw.replace('_', ' ');
        WorldInfo info = mc.getSaveLoader().getWorldInfo(folder);
        if (info == null) {
            testWorldAttempted = true;
            LegacySplitBridge.LOGGER.error("Test save not found: {}", folder);
            return;
        }
        testWorldAttempted = true;
        LegacySplitBridge.LOGGER.info("Test automation opening save {} (folder {})", info.getWorldName(), folder);
        mc.launchIntegratedServer(folder, info.getWorldName(), new WorldSettings(info));
    }

    /**
     * Runs once per client tick after Splitscreen's own tick. Watches the
     * device explicitly assigned to each screen for START ("press Start to
     * join"), instead of auto-assigning controllers to seats.
     */
    public static void tickJoin(Minecraft mc) {
        if (mc == null || mc.world == null || mc.player == null || mc.currentScreen != null) return;
        if (mc.getIntegratedServer() == null) return;
        if (Boolean.getBoolean("mcsplit.testKeyboard") && !testKeyboardChecked) {
            testKeyboardChecked = true;
            KeyBinding forward = mc.gameSettings.keyBindForward;
            KeyBinding.setKeyBindState(forward.getKeyCode(), true);
            KeyBinding.onTick(forward.getKeyCode());
            boolean stillDown = forward.isKeyDown()
                    || ((KeyBindingBridgeAccessor) (Object) forward).bridge$getPressTime() > 0;
            LegacySplitBridge.LOGGER.info(
                    "[split-test] keyboard blocked={}", !stillDown);
        }
        if (Boolean.getBoolean("mcsplit.testMouse") && !testMouseChecked) {
            testMouseChecked = true;
            mc.mouseHelper.mouseXYChange();
            boolean free = !Mouse.isGrabbed();
            boolean zero = mc.mouseHelper.deltaX == 0 && mc.mouseHelper.deltaY == 0;
            LegacySplitBridge.LOGGER.info(
                    "[split-test] mouse free={} deltaZero={}", free, zero);
        }
        try {
            ensureControllerBindings();
            for (int seat = 0; seat < MAX_PLAYERS; seat++) {
                DeviceAssignments.Assignment assignment = DeviceAssignments.get(seat);
                if (seat == 0) {
                    LAST_START[seat] = assignment.isKeyboard() && keyboardStartDown();
                    continue;
                }
                if (Splitscreen.isInGame(seat)) continue;
                boolean start = false;
                if (assignment.isController()) {
                    start = gamepadJustPressed(assignment.controllerKey, Gamepad.START);
                } else if (assignment.isKeyboard()) {
                    boolean down = keyboardStartDown();
                    start = down && !LAST_START[seat];
                    LAST_START[seat] = down;
                } else {
                    LAST_START[seat] = false;
                }
                if (!start) continue;
                ensureCharacterForSeat(seat);
                LegacySplitBridge.LOGGER.info(
                        "Screen {} joining with device {} (START pressed)",
                        seat + 1, assignment.describe());
                ControllerManager.getInstance().suppressStartUntilRelease(seat);
                Splitscreen.join(seat);
            }
        } catch (Throwable t) {
            LegacySplitBridge.LOGGER.error("Failed to handle START-to-join", t);
        }
    }

    private static boolean keyboardStartDown() {
        return Keyboard.isCreated() && (Keyboard.isKeyDown(Keyboard.KEY_ESCAPE)
                || Keyboard.isKeyDown(Keyboard.KEY_RETURN));
    }

    private static void ensureCharacterForSeat(int seat) {
        Set<String> used = new HashSet<String>();
        for (int i = 0; i < MAX_PLAYERS; i++) {
            String inSeat = Splitscreen.characterInSeat(i);
            if (inSeat != null) used.add(inSeat.toLowerCase(Locale.ROOT));
        }
        List<String> available = new ArrayList<String>();
        for (String name : Characters.list()) {
            if (!used.contains(name.toLowerCase(Locale.ROOT))) available.add(name);
        }
        if (!available.isEmpty()) return;
        String name = "Player" + (seat + 1);
        if (!Characters.exists(name)) {
            boolean created = Characters.create(name);
            if (!created) {
                name = "P" + (seat + 1);
                Characters.create(name);
            }
        }
    }

    /** Reads Legacy4J's per-player key state without re-entering KeyBinding.isKeyDown(). */
    public static boolean keyDown(KeyBinding key) {
        return ((KeyBindingBridgeAccessor) (Object) key).bridge$getPressed();
    }

    public static boolean gameplayKeyDown(KeyBinding key) {
        return ControllerManager.getInstance().isGameplayKeyDown(key);
    }

    /** Runs vanilla keybind actions (attack/use/inventory) for the active player. */
    public static void runKeyBinds(Minecraft mc) {
        try {
            ensureReflection();
            processKeyBinds.invoke(mc);
        } catch (Throwable t) {
            LegacySplitBridge.LOGGER.error("Vanilla keybind processing failed in bridge", t);
        }
    }

    public static void vanillaMovement(MovementInput input) {
        Minecraft mc = Minecraft.getMinecraft();
        GameSettings s = mc.gameSettings;
        boolean forward = gameplayKeyDown(s.keyBindForward);
        boolean back = gameplayKeyDown(s.keyBindBack);
        boolean left = gameplayKeyDown(s.keyBindLeft);
        boolean right = gameplayKeyDown(s.keyBindRight);
        input.moveForward = (forward ? 1.0F : 0.0F) - (back ? 1.0F : 0.0F);
        input.moveStrafe = (left ? 1.0F : 0.0F) - (right ? 1.0F : 0.0F);
        input.forwardKeyDown = forward;
        input.backKeyDown = back;
        input.leftKeyDown = left;
        input.rightKeyDown = right;
        input.jump = gameplayKeyDown(s.keyBindJump);
        input.sneak = gameplayKeyDown(s.keyBindSneak);
        if (input.moveForward != 0.0F && input.moveStrafe != 0.0F) {
            input.moveForward *= 0.70710677F;
            input.moveStrafe *= 0.70710677F;
        }
        if (input.sneak) {
            input.moveForward *= 0.3F;
            input.moveStrafe *= 0.3F;
        }
    }

    public static void logScreenKey(GuiScreen screen, int key) {
        if (DEBUG_LOG && Splitscreen.isActive()) {
            LegacySplitBridge.LOGGER.info(
                    "[bridge-test] key p={} screen={} key={}",
                    Gamepad.currentPlayer() + 1,
                    screen == null ? "null" : screen.getClass().getSimpleName(),
                    key);
        }
    }

    private static ControllerState currentState(int player) throws Exception {
        ensureReflection();
        DeviceAssignments.Assignment assignment = DeviceAssignments.get(player);
        if (assignment.isKeyboard()) {
            ControllerState state = csCtor.newInstance();
            fillKeyboardState(state);
            return state;
        }
        if (!assignment.isController()) return null;
        ControllerState state = csCtor.newInstance();
        final ControllerState target = state;
        final int seat = player;
        try {
            Gamepad.forPlayer(seat, () -> {
                try {
                    fillGamepadState(target, seat, assignment);
                } catch (Exception e) {
                    throw new RuntimeException(e);
                }
                return true;
            });
        } catch (RuntimeException e) {
            if (e.getCause() instanceof Exception) throw (Exception) e.getCause();
            throw e;
        }
        return state;
    }

    private static void fillGamepadState(ControllerState state, int player, DeviceAssignments.Assignment assignment) throws Exception {
        String name = assignment.resolvedName == null ? "Controller" : assignment.resolvedName;
        boolean ignoreForTest = Boolean.getBoolean("mcsplit.testIgnorePlayer1") && player == 0;
        setCs(state, "isConnected", true);
        setCs(state, "controllerType", name);
        setCs(state, "leftStickX", ignoreForTest ? 0.0F : Gamepad.leftX());
        setCs(state, "leftStickY", ignoreForTest ? 0.0F : Gamepad.leftY());
        setCs(state, "rightStickX", ignoreForTest ? 0.0F : Gamepad.rightX());
        setCs(state, "rightStickY", ignoreForTest ? 0.0F : Gamepad.rightY());
        setCs(state, "leftStickClick", !ignoreForTest && Gamepad.isDown(Gamepad.LEFT_STICK));
        setCs(state, "rightStickClick", !ignoreForTest && Gamepad.isDown(Gamepad.RIGHT_STICK));
        setCs(state, "leftTrigger", !ignoreForTest && Gamepad.isDown(Gamepad.LT) ? 1.0F : 0.0F);
        setCs(state, "rightTrigger", !ignoreForTest && Gamepad.isDown(Gamepad.RT) ? 1.0F : 0.0F);
        setCs(state, "a", !ignoreForTest && Gamepad.isDown(Gamepad.A));
        setCs(state, "b", !ignoreForTest && Gamepad.isDown(Gamepad.B));
        setCs(state, "x", !ignoreForTest && Gamepad.isDown(Gamepad.X));
        setCs(state, "y", !ignoreForTest && Gamepad.isDown(Gamepad.Y));
        setCs(state, "lb", !ignoreForTest && Gamepad.isDown(Gamepad.LB));
        setCs(state, "rb", !ignoreForTest && Gamepad.isDown(Gamepad.RB));
        setCs(state, "start", !ignoreForTest && Gamepad.isDown(Gamepad.START));
        setCs(state, "back", !ignoreForTest && Gamepad.isDown(Gamepad.BACK));
        setCs(state, "guide", !ignoreForTest && Gamepad.isDown(RawPad.GUIDE));
        setCs(state, "dpadUp", !ignoreForTest && Gamepad.isDown(Gamepad.DPAD_UP));
        setCs(state, "dpadDown", !ignoreForTest && Gamepad.isDown(Gamepad.DPAD_DOWN));
        setCs(state, "dpadLeft", !ignoreForTest && Gamepad.isDown(Gamepad.DPAD_LEFT));
        setCs(state, "dpadRight", !ignoreForTest && Gamepad.isDown(Gamepad.DPAD_RIGHT));
        setCs(state, "touchpadButton", !ignoreForTest && Gamepad.isDown(Gamepad.TOUCHPAD));
        setCs(state, "misc1", !ignoreForTest && Gamepad.isDown(RawPad.GUIDE));
    }

    private static boolean kbd(int key) {
        try {
            return Keyboard.isCreated() && Keyboard.isKeyDown(key);
        } catch (Throwable t) {
            return false;
        }
    }

    /**
     * Keyboard is a first-class screen device. It produces the exact same
     * neutral controller actions as a pad, so every screen uses one mapping
     * model regardless of device type.
     */
    private static void fillKeyboardState(ControllerState state) throws Exception {
        float lx = (kbd(Keyboard.KEY_D) ? 1.0F : 0.0F) - (kbd(Keyboard.KEY_A) ? 1.0F : 0.0F);
        float ly = (kbd(Keyboard.KEY_S) ? 1.0F : 0.0F) - (kbd(Keyboard.KEY_W) ? 1.0F : 0.0F);
        float rx = (kbd(Keyboard.KEY_RIGHT) ? 1.0F : 0.0F) - (kbd(Keyboard.KEY_LEFT) ? 1.0F : 0.0F);
        float ry = (kbd(Keyboard.KEY_DOWN) ? 1.0F : 0.0F) - (kbd(Keyboard.KEY_UP) ? 1.0F : 0.0F);
        setCs(state, "isConnected", true);
        setCs(state, "controllerType", "Keyboard");
        setCs(state, "leftStickX", lx);
        setCs(state, "leftStickY", ly);
        setCs(state, "rightStickX", rx);
        setCs(state, "rightStickY", ry);
        setCs(state, "leftStickClick", kbd(Keyboard.KEY_LMENU));
        setCs(state, "rightStickClick", kbd(Keyboard.KEY_LSHIFT));
        setCs(state, "leftTrigger", kbd(Keyboard.KEY_F) ? 1.0F : 0.0F);
        setCs(state, "rightTrigger", kbd(Keyboard.KEY_LCONTROL) ? 1.0F : 0.0F);
        setCs(state, "a", kbd(Keyboard.KEY_SPACE) || kbd(Keyboard.KEY_RETURN));
        setCs(state, "b", kbd(Keyboard.KEY_BACK));
        setCs(state, "x", kbd(Keyboard.KEY_Q));
        setCs(state, "y", kbd(Keyboard.KEY_E));
        setCs(state, "lb", kbd(Keyboard.KEY_Z));
        setCs(state, "rb", kbd(Keyboard.KEY_C));
        setCs(state, "start", kbd(Keyboard.KEY_ESCAPE));
        setCs(state, "back", kbd(Keyboard.KEY_TAB));
        setCs(state, "guide", false);
        setCs(state, "dpadUp", false);
        setCs(state, "dpadDown", false);
        setCs(state, "dpadLeft", false);
        setCs(state, "dpadRight", false);
        setCs(state, "touchpadButton", kbd(Keyboard.KEY_T));
        setCs(state, "misc1", false);
    }

    private static String currentPadName(int player) {
        DeviceAssignments.Assignment assignment = DeviceAssignments.get(player);
        if (assignment.isKeyboard()) return "Keyboard";
        if (assignment.isController()) {
            return assignment.resolvedName == null ? "Controller" : assignment.resolvedName;
        }
        return "none";
    }

    private static Field findField(Class<?> cls, String name) {
        for (Class<?> c = cls; c != null && c != Object.class; c = c.getSuperclass()) {
            try {
                Field f = c.getDeclaredField(name);
                f.setAccessible(true);
                return f;
            } catch (NoSuchFieldException ignored) {
            }
        }
        throw new IllegalStateException("No field " + name + " on " + cls.getName());
    }

    private static void setCs(ControllerState state, String name, Object value) throws Exception {
        Field f = CS_FIELDS.get(name);
        if (f == null) {
            f = findField(ControllerState.class, name);
            CS_FIELDS.put(name, f);
        }
        if (value instanceof Boolean) {
            f.setBoolean(state, (Boolean) value);
        } else if (value instanceof Float) {
            f.setFloat(state, (Float) value);
        } else {
            f.set(state, value);
        }
    }

    private static Method findMethod(Class<?> cls, String name, Class<?>... params) throws NoSuchMethodException {
        for (Class<?> c = cls; c != null && c != Object.class; c = c.getSuperclass()) {
            try {
                return c.getDeclaredMethod(name, params);
            } catch (NoSuchMethodException ignored) {
            }
        }
        throw new NoSuchMethodException(cls.getName() + "." + name);
    }

    public static synchronized void ensureReflection() throws Exception {
        if (reflectionReady) return;
        csCtor = ControllerState.class.getDeclaredConstructor();
        csCtor.setAccessible(true);
        processKeyBinds = findMethod(Minecraft.class, "func_184117_aA");
        processKeyBinds.setAccessible(true);
        reflectionReady = true;
    }

    private static synchronized void ensureGamepadReflection() throws Exception {
        if (gamepadReflectionReady) return;
        gamepadJustPressed = Gamepad.class.getDeclaredMethod("justPressed", String.class, int.class);
        gamepadJustPressed.setAccessible(true);
        gamepadAssignedField = Gamepad.class.getDeclaredField("ASSIGNED");
        gamepadAssignedField.setAccessible(true);
        gamepadOpenField = Gamepad.class.getDeclaredField("OPEN");
        gamepadOpenField.setAccessible(true);
        gamepadReflectionReady = true;
    }

    private static boolean gamepadJustPressed(String key, int button) throws Exception {
        ensureGamepadReflection();
        return (Boolean) gamepadJustPressed.invoke(null, key, button);
    }
}
