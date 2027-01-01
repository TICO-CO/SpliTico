package dev.mcsplit.bridge;

import com.studiohartman.jamepad.ControllerState;
import dev.mcsplit.bridge.mixin.KeyBindingBridgeAccessor;
import dev.splitscreen.Gamepad;
import dev.splitscreen.Splitscreen;
import dev.splitscreen.input.RawPad;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.GuiScreen;
import net.minecraft.client.settings.GameSettings;
import net.minecraft.client.settings.KeyBinding;
import net.minecraft.util.MovementInput;
import wily.legacy.client.LegacyOptions;
import wily.legacy.client.control.ControllerBinding;
import wily.legacy.client.control.ControllerManager;

import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Glue between Splitscreen Co-op's per-player pad state and Legacy4J's console
 * controller handling. Legacy4J's ControllerManager is a singleton with global
 * state, so its state is snapshotted per PlayerContext.
 */
public final class BridgeController {
    private static final PlayerState[] STATES = new PlayerState[4];
    private static final Map<String, Field> FIELD_CACHE = new HashMap<>();
    private static final Map<String, Field> CS_FIELDS = new HashMap<>();

    private static final boolean DEBUG_LOG =
            Boolean.getBoolean("mcsplit.testLog");

    private static Constructor<ControllerState> csCtor;
    private static Method handleBindings;
    private static Method bindingUpdate;
    private static Method processKeyBinds;
    private static boolean reflectionReady;

    private BridgeController() {
    }

    public static boolean isBridgeActive() {
        Minecraft mc = Minecraft.getMinecraft();
        if (mc == null || mc.player == null || !Splitscreen.isActive()) {
            return false;
        }
        GuiScreen screen = mc.currentScreen;
        // Splitscreen Co-op's own join/character/controller-settings screens keep
        // using Splitscreen's pad handling so players can still join.
        return screen == null || !screen.getClass().getName().startsWith("dev.splitscreen.");
    }

    /** True while any player is rendered in a split-screen viewport. */
    public static boolean isSplitViewportActive() {
        Minecraft mc = Minecraft.getMinecraft();
        return mc != null && mc.player != null && Splitscreen.isActive();
    }

    /**
     * Legacy4J's auto GUI scale is based on viewport height alone. Cap it so
     * the fixed-width Legacy4J screens (348px crafting/inventory, 450px
     * advancements, 328px SD leaderboards) still fit inside a split viewport.
     */
    public static int splitSafeAutoGuiScale(int displayWidth, int displayHeight) {
        int standardHeight = Math.round(displayHeight / 180.0F) * 180;
        boolean sd = LegacyOptions.getUIMode().isSD();
        int heightScale = Math.max(1, Math.round(standardHeight / (sd ? 240.0F : 360.0F)));
        int minLogicalWidth = sd ? 340 : 480;
        int widthScale = Math.max(1, displayWidth / minLogicalWidth);
        return Math.min(heightScale, widthScale);
    }

    public static void saveState(int index, Minecraft mc) {
        try {
            STATES[index] = capture(mc);
        } catch (Throwable t) {
            LegacySplitBridge.LOGGER.error("Failed to save Legacy4J state for player {}", index + 1, t);
        }
    }

    public static void loadState(int index, Minecraft mc) {
        try {
            PlayerState state = STATES[index];
            if (state == null) {
                state = freshState(mc);
                STATES[index] = state;
            }
            apply(mc, state);
        } catch (Throwable t) {
            LegacySplitBridge.LOGGER.error("Failed to load Legacy4J state for player {}", index + 1, t);
        }
    }

    /** Called inside Splitscreen.runAs() for each secondary viewport, before rendering it. */
    public static void updateForContext() {
        if (!isBridgeActive()) {
            return;
        }
        ControllerManager.getInstance().update();
    }

    /** Replaces Legacy4J's ControllerManager.update(). */
    public static boolean updateManager() {
        try {
            ensureReflection();
            ControllerManager mgr = ControllerManager.getInstance();
            long now = System.currentTimeMillis();
            long last = getLong(mgr, "lastUpdateMillis");
            int ticks = last == 0L ? 1 : clamp((int) (now - last), 1, 32);
            setInt(mgr, "inputTicks", ticks);
            setLong(mgr, "lastUpdateMillis", now);

            ControllerState state = isBridgeActive() ? currentState() : null;
            setObject(mgr, "connectedName", state != null ? currentPadName() : null);
            if (state == null) {
                setBoolean(mgr, "controllerTheLastInput", false);
            }
            for (ControllerBinding binding : ControllerBinding.ALL) {
                bindingUpdate.invoke(binding, state);
                if (binding.state().pressed) {
                    setBoolean(mgr, "controllerTheLastInput", true);
                }
            }
            closeLegacyCraftingOnStart();
            debugLogScreen("before");
            handleBindings.invoke(mgr);
            debugLogScreen("after");
        } catch (Throwable t) {
            LegacySplitBridge.LOGGER.error("Legacy4J controller update failed in bridge", t);
        }
        return true;
    }

    private static void debugLogScreen(String phase) {
        if (!DEBUG_LOG || !Splitscreen.isActive()) {
            return;
        }
        Minecraft mc = Minecraft.getMinecraft();
        GuiScreen screen = mc.currentScreen;
        if (screen == null) {
            return;
        }
        ControllerManager mgr = ControllerManager.getInstance();
        float[] pt = mgr.getPointer(screen);
        int[] vm = mgr.getVirtualMouse(screen);
        wily.legacy.client.control.BindingState.Axis stick =
                ControllerBinding.LEFT_STICK.axis();
        LegacySplitBridge.LOGGER.info(
                "[bridge-test] {} p={} screen={} dpad={}{}{}{} stick={},{},{} pt={},{} vm={},{}",
                phase,
                Gamepad.currentPlayer() + 1,
                screen.getClass().getSimpleName(),
                Gamepad.isDown(Gamepad.DPAD_UP) ? 1 : 0,
                Gamepad.isDown(Gamepad.DPAD_DOWN) ? 1 : 0,
                Gamepad.isDown(Gamepad.DPAD_LEFT) ? 1 : 0,
                Gamepad.isDown(Gamepad.DPAD_RIGHT) ? 1 : 0,
                stick.pressed ? 1 : 0,
                String.format(java.util.Locale.ROOT, "%.3f", stick.x),
                String.format(java.util.Locale.ROOT, "%.3f", stick.y),
                pt == null ? "-" : String.format(java.util.Locale.ROOT, "%.1f", pt[0]),
                pt == null ? "-" : String.format(java.util.Locale.ROOT, "%.1f", pt[1]),
                vm == null ? "-" : vm[0] + "," + vm[1]);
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

    /**
     * Legacy4J only closes GuiContainer screens on Start, but its replacement
     * crafting screen extends GuiScreen directly, so Start does nothing there.
     */
    private static void closeLegacyCraftingOnStart() {
        Minecraft mc = Minecraft.getMinecraft();
        GuiScreen screen = mc.currentScreen;
        if (screen == null || mc.player == null || !ControllerBinding.START.state().justPressed) {
            return;
        }
        if (!"wily.legacy.client.screen.LegacyCraftingScreen".equals(screen.getClass().getName())) {
            return;
        }
        if (ControllerManager.getInstance().getKeyboard().isOpen(screen)) {
            return;
        }
        ControllerBinding.START.state().justPressed = false;
        mc.player.closeScreen();
    }

    /** Reads Legacy4J's per-player key state without re-entering KeyBinding.isKeyDown(). */
    public static boolean keyDown(KeyBinding key) {
        return ((KeyBindingBridgeAccessor) (Object) key).bridge$getPressed();
    }

    /** Runs vanilla keybind actions (attack/use/inventory) for a secondary player. */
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
        boolean forward = keyDown(s.keyBindForward);
        boolean back = keyDown(s.keyBindBack);
        boolean left = keyDown(s.keyBindLeft);
        boolean right = keyDown(s.keyBindRight);
        input.moveForward = (forward ? 1.0F : 0.0F) - (back ? 1.0F : 0.0F);
        input.moveStrafe = (right ? 1.0F : 0.0F) - (left ? 1.0F : 0.0F);
        input.forwardKeyDown = forward;
        input.backKeyDown = back;
        input.leftKeyDown = left;
        input.rightKeyDown = right;
        input.jump = keyDown(s.keyBindJump);
        input.sneak = keyDown(s.keyBindSneak);
        if (input.moveForward != 0.0F && input.moveStrafe != 0.0F) {
            input.moveForward *= 0.70710677F;
            input.moveStrafe *= 0.70710677F;
        }
        if (input.sneak) {
            input.moveForward *= 0.3F;
            input.moveStrafe *= 0.3F;
        }
    }

    private static ControllerState currentState() throws Exception {
        ensureReflection();
        ControllerState state = csCtor.newInstance();
        boolean connected = true;
        String name = currentPadName();
        setCs(state, "isConnected", connected);
        setCs(state, "controllerType", name);
        setCs(state, "leftStickX", Gamepad.leftX());
        setCs(state, "leftStickY", Gamepad.leftY());
        setCs(state, "rightStickX", Gamepad.rightX());
        setCs(state, "rightStickY", Gamepad.rightY());
        setCs(state, "leftStickClick", Gamepad.isDown(Gamepad.LEFT_STICK));
        setCs(state, "rightStickClick", Gamepad.isDown(Gamepad.RIGHT_STICK));
        setCs(state, "leftTrigger", Gamepad.isDown(Gamepad.LT) ? 1.0F : 0.0F);
        setCs(state, "rightTrigger", Gamepad.isDown(Gamepad.RT) ? 1.0F : 0.0F);
        setCs(state, "a", Gamepad.isDown(Gamepad.A));
        setCs(state, "b", Gamepad.isDown(Gamepad.B));
        setCs(state, "x", Gamepad.isDown(Gamepad.X));
        setCs(state, "y", Gamepad.isDown(Gamepad.Y));
        setCs(state, "lb", Gamepad.isDown(Gamepad.LB));
        setCs(state, "rb", Gamepad.isDown(Gamepad.RB));
        setCs(state, "start", Gamepad.isDown(Gamepad.START));
        setCs(state, "back", Gamepad.isDown(Gamepad.BACK));
        setCs(state, "guide", Gamepad.isDown(RawPad.GUIDE));
        setCs(state, "dpadUp", Gamepad.isDown(Gamepad.DPAD_UP));
        setCs(state, "dpadDown", Gamepad.isDown(Gamepad.DPAD_DOWN));
        setCs(state, "dpadLeft", Gamepad.isDown(Gamepad.DPAD_LEFT));
        setCs(state, "dpadRight", Gamepad.isDown(Gamepad.DPAD_RIGHT));
        setCs(state, "touchpadButton", Gamepad.isDown(Gamepad.TOUCHPAD));
        setCs(state, "misc1", Gamepad.isDown(RawPad.GUIDE));
        return state;
    }

    private static String currentPadName() {
        String name = Gamepad.nameOf(Gamepad.currentPlayer());
        return name == null || "none".equals(name) ? "Controller" : name;
    }

    @SuppressWarnings("unchecked")
    private static PlayerState capture(Minecraft mc) throws Exception {
        ControllerManager mgr = ControllerManager.getInstance();
        PlayerState st = new PlayerState();
        st.lastUpdateMillis = getLong(mgr, "lastUpdateMillis");
        st.inputTicks = getInt(mgr, "inputTicks");
        st.controllerTheLastInput = getBoolean(mgr, "controllerTheLastInput");
        st.connectedName = (String) getObject(mgr, "connectedName");
        st.toggledKeys = new HashSet<KeyBinding>((Set<KeyBinding>) getObject(mgr, "toggledKeys"));
        st.quickMoving = getStaticBoolean(ControllerManager.class, "quickMoving");
        st.nav = snapshotBean(getObject(mgr, "navigation"));
        st.keyboard = snapshotBean(getObject(mgr, "keyboard"));

        st.bindings = new ArrayList<Map<String, Object>>();
        for (ControllerBinding binding : ControllerBinding.ALL) {
            st.bindings.add(snapshotBean(binding.state()));
        }

        KeyBinding[] keys = mc.gameSettings.keyBindings;
        st.keyPressed = new boolean[keys.length];
        st.keyPressTime = new int[keys.length];
        for (int i = 0; i < keys.length; i++) {
            KeyBindingBridgeAccessor accessor = (KeyBindingBridgeAccessor) (Object) keys[i];
            st.keyPressed[i] = accessor.bridge$getPressed();
            st.keyPressTime[i] = accessor.bridge$getPressTime();
        }
        return st;
    }

    @SuppressWarnings("unchecked")
    private static void apply(Minecraft mc, PlayerState st) throws Exception {
        ControllerManager mgr = ControllerManager.getInstance();
        setLong(mgr, "lastUpdateMillis", st.lastUpdateMillis);
        setInt(mgr, "inputTicks", st.inputTicks);
        setBoolean(mgr, "controllerTheLastInput", st.controllerTheLastInput);
        setObject(mgr, "connectedName", st.connectedName);
        Set<KeyBinding> toggled = (Set<KeyBinding>) getObject(mgr, "toggledKeys");
        toggled.clear();
        toggled.addAll(st.toggledKeys);
        setStatic(ControllerManager.class, "quickMoving", st.quickMoving);
        restoreBean(getObject(mgr, "navigation"), st.nav);
        restoreBean(getObject(mgr, "keyboard"), st.keyboard);

        for (int i = 0; i < ControllerBinding.ALL.size(); i++) {
            restoreBean(ControllerBinding.ALL.get(i).state(), st.bindings.get(i));
        }
        KeyBinding[] keys = mc.gameSettings.keyBindings;
        for (int i = 0; i < keys.length && i < st.keyPressed.length; i++) {
            KeyBindingBridgeAccessor accessor = (KeyBindingBridgeAccessor) (Object) keys[i];
            accessor.bridge$setPressed(st.keyPressed[i]);
            accessor.bridge$setPressTime(st.keyPressTime[i]);
        }
    }

    private static PlayerState freshState(Minecraft mc) throws Exception {
        PlayerState st = capture(mc);
        st.lastUpdateMillis = 0L;
        st.inputTicks = 1;
        st.controllerTheLastInput = false;
        st.connectedName = null;
        st.toggledKeys.clear();
        st.quickMoving = false;

        for (Map<String, Object> b : st.bindings) {
            b.put("justPressed", false);
            b.put("pressed", false);
            b.put("released", false);
            // BindingState starts with timePressed = previousTimePressed = -1.
            // Zero here makes crossedTime(0) fail, swallowing a player's first tap.
            b.put("timePressed", -1);
            b.put("previousTimePressed", -1);
            b.put("blockAmount", 0);
            if (b.containsKey("x")) {
                b.put("x", 0.0F);
                b.put("y", 0.0F);
            }
        }
        st.nav.put("screen", null);
        st.nav.put("focused", null);
        st.nav.put("cursorDisabled", false);
        st.nav.put("cursorHidden", false);
        st.nav.put("lastMouseX", Integer.MIN_VALUE);
        st.nav.put("lastMouseY", Integer.MIN_VALUE);
        st.nav.put("pointerX", 0.0D);
        st.nav.put("pointerY", 0.0D);
        st.nav.put("pointerVirtual", false);
        st.nav.put("heldClick", null);
        st.nav.put("virtualMouse", null);
        st.nav.put("justOpened", false);
        st.nav.put("distributing", false);

        st.keyboard.put("screen", null);
        st.keyboard.put("focused", 0);
        st.keyboard.put("shift", false);
        st.keyboard.put("shiftLock", false);
        st.keyboard.put("heldKey", null);

        for (int i = 0; i < st.keyPressed.length; i++) {
            st.keyPressed[i] = false;
            st.keyPressTime[i] = 0;
        }
        return st;
    }

    private static Map<String, Object> snapshotBean(Object bean) throws Exception {
        Map<String, Object> out = new LinkedHashMap<String, Object>();
        for (Class<?> c = bean.getClass(); c != null && c != Object.class; c = c.getSuperclass()) {
            for (Field f : c.getDeclaredFields()) {
                int mod = f.getModifiers();
                if (Modifier.isStatic(mod) || Modifier.isFinal(mod)) {
                    continue;
                }
                f.setAccessible(true);
                out.put(f.getName(), copyValue(f.get(bean)));
            }
        }
        return out;
    }

    private static void restoreBean(Object bean, Map<String, Object> snapshot) throws Exception {
        for (Map.Entry<String, Object> entry : snapshot.entrySet()) {
            Field f = findField(bean.getClass(), entry.getKey());
            f.setAccessible(true);
            f.set(bean, copyValue(entry.getValue()));
        }
    }

    private static Object copyValue(Object value) {
        if (value instanceof boolean[]) {
            return ((boolean[]) value).clone();
        }
        if (value instanceof int[]) {
            return ((int[]) value).clone();
        }
        if (value instanceof float[]) {
            return ((float[]) value).clone();
        }
        if (value instanceof byte[]) {
            return ((byte[]) value).clone();
        }
        if (value instanceof Map) {
            return new LinkedHashMap<Object, Object>((Map<?, ?>) value);
        }
        if (value instanceof Set) {
            return new LinkedHashSet<Object>((Set<?>) value);
        }
        if (value instanceof List) {
            return new ArrayList<Object>((List<?>) value);
        }
        return value;
    }

    private static Field findField(Class<?> cls, String name) {
        String key = cls.getName() + "." + name;
        Field cached = FIELD_CACHE.get(key);
        if (cached != null) {
            return cached;
        }
        for (Class<?> c = cls; c != null && c != Object.class; c = c.getSuperclass()) {
            try {
                Field f = c.getDeclaredField(name);
                f.setAccessible(true);
                FIELD_CACHE.put(key, f);
                return f;
            } catch (NoSuchFieldException ignored) {
            }
        }
        throw new IllegalStateException("No field " + name + " on " + cls.getName());
    }

    private static Object getObject(Object target, String name) throws Exception {
        return findField(target.getClass(), name).get(target);
    }

    private static long getLong(Object target, String name) throws Exception {
        return findField(target.getClass(), name).getLong(target);
    }

    private static int getInt(Object target, String name) throws Exception {
        return findField(target.getClass(), name).getInt(target);
    }

    private static boolean getBoolean(Object target, String name) throws Exception {
        return findField(target.getClass(), name).getBoolean(target);
    }

    private static void setObject(Object target, String name, Object value) throws Exception {
        findField(target.getClass(), name).set(target, value);
    }

    private static void setLong(Object target, String name, long value) throws Exception {
        findField(target.getClass(), name).setLong(target, value);
    }

    private static void setInt(Object target, String name, int value) throws Exception {
        findField(target.getClass(), name).setInt(target, value);
    }

    private static void setBoolean(Object target, String name, boolean value) throws Exception {
        findField(target.getClass(), name).setBoolean(target, value);
    }

    private static boolean getStaticBoolean(Class<?> cls, String name) throws Exception {
        return findField(cls, name).getBoolean(null);
    }

    private static void setStatic(Class<?> cls, String name, Object value) throws Exception {
        findField(cls, name).set(null, value);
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

    public static synchronized void ensureReflection() throws Exception {
        if (reflectionReady) {
            return;
        }
        csCtor = ControllerState.class.getDeclaredConstructor();
        csCtor.setAccessible(true);
        handleBindings = findMethod(ControllerManager.class, "handleBindings");
        handleBindings.setAccessible(true);
        bindingUpdate = findMethod(ControllerBinding.class, "update", ControllerState.class);
        bindingUpdate.setAccessible(true);
        processKeyBinds = findMethod(Minecraft.class, "func_184117_aA");
        processKeyBinds.setAccessible(true);
        reflectionReady = true;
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

    private static int clamp(int value, int min, int max) {
        return value < min ? min : (value > max ? max : value);
    }

    private static final class PlayerState {
        long lastUpdateMillis;
        int inputTicks;
        boolean controllerTheLastInput;
        String connectedName;
        Set<KeyBinding> toggledKeys;
        boolean quickMoving;
        Map<String, Object> nav;
        Map<String, Object> keyboard;
        List<Map<String, Object>> bindings;
        boolean[] keyPressed;
        int[] keyPressTime;
    }
}
