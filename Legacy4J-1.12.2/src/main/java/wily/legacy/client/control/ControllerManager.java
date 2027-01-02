package wily.legacy.client.control;

import com.studiohartman.jamepad.Configuration;
import com.studiohartman.jamepad.ControllerIndex;
import com.studiohartman.jamepad.ControllerState;
import java.io.IOException;
import java.util.Collections;
import java.util.IdentityHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.GuiIngameMenu;
import net.minecraft.client.gui.GuiScreen;
import net.minecraft.client.gui.inventory.GuiContainer;
import net.minecraft.client.gui.toasts.SystemToast;
import net.minecraft.client.settings.GameSettings;
import net.minecraft.client.settings.KeyBinding;
import net.minecraft.util.ScreenShotHelper;
import net.minecraft.util.math.MathHelper;
import net.minecraft.util.math.RayTraceResult;
import net.minecraft.util.text.TextComponentString;
import net.minecraft.util.text.TextComponentTranslation;
import org.lwjgl.opengl.Display;
import wily.legacy.Legacy4J;
import wily.legacy.client.LegacyClientEvents;
import wily.legacy.client.LegacyOptions;
import wily.legacy.client.ScreenshotToast;
import wily.legacy.client.screen.LegacyPauseScreen;
import wily.legacy.mixin.client.GuiScreenAccessor;
import wily.legacy.mixin.client.KeyBindingAccessor;

public final class ControllerManager {
    private static final ControllerManager INSTANCE = new ControllerManager();
    private static final int MAX_INPUT_TICKS = 32;
    private static final int MAX_PLAYERS = 4;
    private static final boolean BACKGROUND_INPUT = Boolean.getBoolean("legacy.backgroundControllerInput");
    private static final boolean DEBUG_INPUT = Boolean.getBoolean("legacy.controllerDebug");
    private final Minecraft minecraft = Minecraft.getMinecraft();
    private final PlayerContext[] contexts = new PlayerContext[MAX_PLAYERS];
    private int activePlayer;
    private static boolean externalMovement;
    private com.studiohartman.jamepad.ControllerManager jamepad;
    private boolean initFailed;

    private ControllerManager() {
    }

    public static ControllerManager getInstance() {
        return INSTANCE;
    }

    public static boolean allowsBackgroundInput() {
        return BACKGROUND_INPUT;
    }

    public static void setExternalMovement(boolean enabled) {
        externalMovement = enabled;
    }

    public static boolean usesExternalMovement() {
        return externalMovement;
    }

    public void setActivePlayer(int index) {
        if (index >= 0 && index < MAX_PLAYERS) activePlayer = index;
    }

    public int getActivePlayer() {
        return activePlayer;
    }

    public void suppressStartUntilRelease(int player) {
        if (player < 0 || player >= MAX_PLAYERS) return;
        int previous = activePlayer;
        setActivePlayer(player);
        context().suppressStart = true;
        setActivePlayer(previous);
    }

    public void resetPlayer(int index) {
        if (index < 0 || index >= MAX_PLAYERS) return;
        contexts[index] = null;
        if (activePlayer == index) activePlayer = 0;
    }

    public void resetAllPlayers() {
        for (int i = 0; i < MAX_PLAYERS; i++) contexts[i] = null;
        activePlayer = 0;
    }

    private PlayerContext context() {
        int index = activePlayer >= 0 && activePlayer < MAX_PLAYERS ? activePlayer : 0;
        PlayerContext context = contexts[index];
        if (context == null) {
            context = new PlayerContext();
            contexts[index] = context;
        }
        return context;
    }

    BindingState getBindingState(ControllerBinding binding) {
        PlayerContext context = context();
        BindingState state = context.bindings.get(binding);
        if (state == null) {
            state = binding.createState();
            context.bindings.put(binding, state);
        }
        return state;
    }

    public boolean isInputSuppressed() {
        return context().suppressUntilCentered;
    }

    private static boolean sticksCentered(ControllerState state) {
        return Math.abs(state.leftStickX) <= 0.35F && Math.abs(state.leftStickY) <= 0.35F
                && Math.abs(state.rightStickX) <= 0.35F && Math.abs(state.rightStickY) <= 0.35F
                && state.leftTrigger < 0.4F && state.rightTrigger < 0.4F;
    }

    public static boolean isQuickMoving() {
        return INSTANCE.context().quickMoving;
    }

    static void setQuickMoving(boolean moving) {
        INSTANCE.context().quickMoving = moving;
    }

    public KeyboardOverlay getKeyboard() {
        return context().keyboard;
    }

    public float[] getPointer(GuiScreen screen) {
        return context().navigation.getPointer(screen);
    }

    public void focus(Object target) {
        context().navigation.setFocused(target);
    }

    public int[] getVirtualMouse(GuiScreen screen) {
        return context().navigation.getVirtualMouse(screen);
    }

    public int getInputTicks() {
        return context().inputTicks;
    }

    public boolean isConnected() {
        return context().connectedName != null;
    }

    public String getConnectedName() {
        return context().connectedName;
    }

    public String getControllerName(int index) {
        if (jamepad == null || index < 0 || index >= jamepad.getNumControllers()) return null;
        try {
            return jamepad.getControllerIndex(index).getName();
        } catch (Throwable throwable) {
            return null;
        }
    }

    public void selectController(int index) {
        if (LegacyOptions.selectedController == index) return;
        LegacyOptions.selectedController = index;
        context().connectedName = null;
    }

    public String getGlyphSet() {
        if (LegacyOptions.controllerIcons != null && !"auto".equals(LegacyOptions.controllerIcons)) return LegacyOptions.controllerIcons;
        String name = context().connectedName == null ? "" : context().connectedName.toLowerCase(Locale.ROOT);
        if (name.contains("ps5") || name.contains("dualsense")) return "ps5";
        if (name.contains("ps4") || name.contains("dualshock 4")) return "ps4";
        if (name.contains("ps3") || name.contains("dualshock 3") || name.contains("playstation 3")) return "ps3";
        if (name.contains("vita")) return "psvita";
        if (name.contains("xbox 360")) return "x360";
        if (name.contains("xbox")) return "xone";
        if (name.contains("wii u")) return "wii_u";
        if (name.contains("switch") || name.contains("joy-con") || name.contains("nintendo")) return "switch";
        if (name.contains("stadia")) return "stadia";
        if (name.contains("steam")) return "steam";
        return "x360";
    }

    public boolean isControllerTheLastInput() {
        return context().controllerTheLastInput;
    }
    public boolean isGameplayKeyDown(KeyBinding keyBinding) {
        if (minecraft.currentScreen != null) return false;
        PlayerContext context = context();
        if (isToggle(keyBinding)) return context.toggledKeys.contains(keyBinding);
        ControllerBinding binding = ControllerMappings.get(keyBinding);
        return binding != null && binding.state().pressed;
    }


    public void setControllerTheLastInput(boolean controllerTheLastInput) {
        context().controllerTheLastInput = controllerTheLastInput;
    }

    private boolean init() {
        if (jamepad != null) return true;
        if (initFailed) return false;
        try {
            Configuration configuration = new Configuration();
            configuration.maxNumControllers = 4;
            jamepad = new com.studiohartman.jamepad.ControllerManager(configuration, "/assets/legacy/gamecontrollerdb.txt");
            jamepad.initSDLGamepad();
            return true;
        } catch (Throwable throwable) {
            initFailed = true;
            jamepad = null;
            Legacy4J.LOGGER.warn("Controller support is unavailable", throwable);
            return false;
        }
    }

    public void update() {
        PlayerContext context = context();
        long now = Minecraft.getSystemTime();
        ControllerState state = null;
        if (LegacyOptions.controllerSupport && init()) {
            try {
                if (jamepad.update()) {
                    context.suppressUntilCentered = true;
                    context.connectedName = null;
                    Legacy4J.LOGGER.info("Controller topology changed; waiting for sticks to center");
                }
                state = readController(context);
            } catch (Throwable throwable) {
                Legacy4J.LOGGER.warn("Controller update failed", throwable);
            }
        } else if (context.connectedName != null) {
            onDisconnected(context);
        }
        if (!Display.isActive() && !BACKGROUND_INPUT) state = null;
        applyControllerState(context, state, now, false);
    }

    /** Updates the active split-screen player from Splitscreen Co-op's pad state. */
    public void updateSplitForPlayer(int player, ControllerState state, String controllerName) {
        updateSplitForPlayer(player, state, controllerName, true);
    }

    public void updateSplitForPlayer(int player, ControllerState state, String controllerName, boolean processInput) {
        if (player < 0 || player >= MAX_PLAYERS) player = 0;
        setActivePlayer(player);
        PlayerContext context = context();
        String previous = context.connectedName;
        context.connectedName = state != null ? controllerName : null;
        context.suppressUntilCentered = false;
        if (state != null && !controllerName.equals(previous)) {
            Legacy4J.LOGGER.info("Controller connected: {}", controllerName);
        }
        applyControllerState(context, state, Minecraft.getSystemTime(), true, processInput);
    }

    private void applyControllerState(PlayerContext context, ControllerState state, long now, boolean resetLastInputWhenMissing) {
        applyControllerState(context, state, now, resetLastInputWhenMissing, true);
    }

    private void applyControllerState(PlayerContext context, ControllerState state, long now, boolean resetLastInputWhenMissing, boolean processInput) {
        context.inputTicks = context.lastUpdateMillis == 0 ? 1 : MathHelper.clamp((int) (now - context.lastUpdateMillis), 1, MAX_INPUT_TICKS);
        context.lastUpdateMillis = now;
        if (context.suppressUntilCentered && state != null && sticksCentered(state)) {
            context.suppressUntilCentered = false;
            Legacy4J.LOGGER.info(
                    "Controller recentered; input enabled rawL=({}, {}) rawR=({}, {})",
                    state.leftStickX, state.leftStickY, state.rightStickX, state.rightStickY);
        }
        if (state == null && resetLastInputWhenMissing) context.controllerTheLastInput = false;
        for (ControllerBinding binding : ControllerBinding.ALL) {
            binding.update(state);
            if (binding.state().pressed) context.controllerTheLastInput = true;
        }
        if (DEBUG_INPUT && state != null && now - context.lastDebugMillis > 150L) {
            BindingState.Axis left = ControllerBinding.LEFT_STICK.axis();
            BindingState.Axis right = ControllerBinding.RIGHT_STICK.axis();
            boolean active = Math.abs(state.leftStickX) > 0.05F || Math.abs(state.leftStickY) > 0.05F
                    || Math.abs(state.rightStickX) > 0.05F || Math.abs(state.rightStickY) > 0.05F
                    || left.pressed || right.pressed
                    || state.dpadUp || state.dpadDown || state.dpadLeft || state.dpadRight;
            if (active) {
                context.lastDebugMillis = now;
                Legacy4J.LOGGER.info(
                        "Controller axes p={} rawL=({}, {}) rawR=({}, {}) effL=({}, {}) effR=({}, {}) "
                                + "dirs U={} D={} L={} R={} dpad=({},{},{},{}) invertLeftX={} invertLeftY={}",
                        activePlayer + 1,
                        state.leftStickX, state.leftStickY, state.rightStickX, state.rightStickY,
                        left.x, left.y, right.x, right.y,
                        ControllerBinding.LEFT_STICK_UP.state().pressed,
                        ControllerBinding.LEFT_STICK_DOWN.state().pressed,
                        ControllerBinding.LEFT_STICK_LEFT.state().pressed,
                        ControllerBinding.LEFT_STICK_RIGHT.state().pressed,
                        state.dpadUp, state.dpadDown, state.dpadLeft, state.dpadRight,
                        LegacyOptions.controllerInvertLeftX, LegacyOptions.controllerInvertLeftY);
            }
        }
        if (processInput) handleBindings(context);
    }

    private int findSelectedControllerIndex() {
        String wanted = LegacyOptions.selectedControllerName;
        if (wanted != null && !wanted.trim().isEmpty()) {
            String needle = wanted.trim().toLowerCase(Locale.ROOT);
            int count = jamepad.getNumControllers();
            for (int i = 0; i < count; i++) {
                try {
                    String name = jamepad.getControllerIndex(i).getName();
                    if (name != null && name.toLowerCase(Locale.ROOT).contains(needle)) return i;
                } catch (Throwable ignored) {
                }
            }
            return -1;
        }
        return Math.max(0, LegacyOptions.selectedController);
    }

    private ControllerState readController(PlayerContext context) {
        int index = findSelectedControllerIndex();
        if (index < 0 || index >= jamepad.getNumControllers()) {
            if (context.connectedName != null) onDisconnected(context);
            return null;
        }
        ControllerState state = jamepad.getState(index);
        if (!state.isConnected) {
            if (context.connectedName != null) onDisconnected(context);
            return null;
        }
        if (context.connectedName == null) onConnected(context, jamepad.getControllerIndex(index));
        return state;
    }

    private void onConnected(PlayerContext context, ControllerIndex index) {
        try {
            context.connectedName = index.getName();
        } catch (Throwable throwable) {
            context.connectedName = "";
        }
        Legacy4J.LOGGER.info("Controller connected: {}", context.connectedName);
        if (LegacyOptions.controllerToasts) SystemToast.addOrUpdate(minecraft.getToastGui(), SystemToast.Type.TUTORIAL_HINT, new TextComponentTranslation("legacy.controller.detected"), new TextComponentString(context.connectedName));
    }

    private void onDisconnected(PlayerContext context) {
        Legacy4J.LOGGER.info("Controller disconnected: {}", context.connectedName);
        if (LegacyOptions.controllerToasts) SystemToast.addOrUpdate(minecraft.getToastGui(), SystemToast.Type.TUTORIAL_HINT, new TextComponentTranslation("legacy.controller.disconnected"), new TextComponentString(context.connectedName));
        context.connectedName = null;
    }

    private void handleBindings(PlayerContext context) {
        GuiScreen screen = minecraft.currentScreen;
        if (!context.keyboard.isOpen(screen)) context.keyboard.close();
        boolean startJustPressed = ControllerBinding.START.state().justPressed;
        if (context.suppressStart) {
            if (!ControllerBinding.START.state().pressed) context.suppressStart = false;
            startJustPressed = false;
        }
        if (startJustPressed && !context.keyboard.isOpen(screen)) {
            if (screen == null) {
                if (minecraft.player != null) minecraft.displayInGameMenu();
            } else if (screen instanceof GuiContainer
                    || "wily.legacy.client.screen.LegacyCraftingScreen".equals(screen.getClass().getName())) {
                minecraft.player.closeScreen();
            } else if (screen instanceof GuiIngameMenu || screen instanceof LegacyPauseScreen) {
                minecraft.displayGuiScreen(null);
                minecraft.setIngameFocus();
            }
            screen = minecraft.currentScreen;
        }
        if (screen != null) releaseGameplayKeys(context);
        if (screen instanceof ControllerScreen && ((ControllerScreen) screen).captureControllerInput()) return;
        context.navigation.update(screen);
        if (screen != null) return;
        if (minecraft.player == null) {
            context.toggledKeys.clear();
            return;
        }
        updateCamera(context);
        if (ControllerBinding.CAPTURE.state().justPressed) ScreenshotToast.handle(ScreenShotHelper.saveScreenshot(minecraft.gameDir, minecraft.displayWidth, minecraft.displayHeight, minecraft.getFramebuffer()));
        for (KeyBinding keyBinding : minecraft.gameSettings.keyBindings) {
            ControllerBinding binding = ControllerMappings.get(keyBinding);
            if (binding != null) applyKeyBinding(context, binding.state(), keyBinding);
        }
        LegacyClientEvents.handleLegacyKeys(minecraft);
    }

    private void releaseGameplayKeys(PlayerContext context) {
        context.toggledKeys.clear();
        for (KeyBinding keyBinding : minecraft.gameSettings.keyBindings) {
            if (ControllerMappings.get(keyBinding) == null) continue;
            KeyBindingAccessor accessor = (KeyBindingAccessor) keyBinding;
            accessor.legacy$setPressed(false);
            accessor.legacy$setPressTime(0);
        }
    }

    private void applyKeyBinding(PlayerContext context, BindingState state, KeyBinding keyBinding) {
        KeyBindingAccessor accessor = (KeyBindingAccessor) keyBinding;
        if (isToggle(keyBinding)) {
            if (state.justPressed) {
                if (context.toggledKeys.add(keyBinding)) {
                    accessor.legacy$setPressTime(accessor.legacy$getPressTime() + 1);
                } else {
                    context.toggledKeys.remove(keyBinding);
                    accessor.legacy$setPressed(false);
                }
            }
            if (context.toggledKeys.contains(keyBinding)) accessor.legacy$setPressed(true);
            return;
        }
        if (context.toggledKeys.remove(keyBinding)) accessor.legacy$setPressed(false);
        boolean attack = keyBinding == minecraft.gameSettings.keyBindAttack;
        boolean creativeBlock = attack && minecraft.player.capabilities.isCreativeMode && minecraft.objectMouseOver != null && minecraft.objectMouseOver.typeOfHit == RayTraceResult.Type.BLOCK;
        if (state.canClick() && (!creativeBlock || state.justPressed)) accessor.legacy$setPressTime(accessor.legacy$getPressTime() + 1);
        if (state.pressed && (state.canClick() || state.crossedTime(0))) accessor.legacy$setPressed(true);
        else if (state.released) accessor.legacy$setPressed(false);
        if (!state.pressed) return;
        if (keyBinding == minecraft.gameSettings.keyBindTogglePerspective || keyBinding == minecraft.gameSettings.keyBindUseItem) state.block();
        else if (attack) state.onceClick(-state.getDefaultDelay() * (minecraft.player.capabilities.disableDamage ? 3 : 5));
    }

    private boolean isToggle(KeyBinding keyBinding) {
        GameSettings settings = minecraft.gameSettings;
        if (keyBinding == settings.keyBindSneak) return LegacyOptions.controllerToggleCrouch;
        if (keyBinding == settings.keyBindSprint) return LegacyOptions.controllerToggleSprint;
        if (keyBinding == settings.keyBindUseItem) return LegacyOptions.controllerToggleUse;
        if (keyBinding == settings.keyBindAttack) return LegacyOptions.controllerToggleAttack;
        return false;
    }

    private void updateCamera(PlayerContext context) {
        BindingState.Axis stick = ControllerBinding.RIGHT_STICK.axis();
        if (!stick.pressed || (!minecraft.inGameHasFocus && !BACKGROUND_INPUT) || (!Display.isActive() && !BACKGROUND_INPUT)) return;
        double speed = Math.pow(LegacyOptions.controllerSensitivity * 0.6 + 0.2, 3) * 7.5 * context.inputTicks;
        minecraft.player.turn((float) (getCameraCurve(stick.getSmoothX()) * speed), (float) (-getCameraCurve(stick.getSmoothY()) * speed * (LegacyOptions.invertYController ? -1 : 1)));
    }

    private static float getCameraCurve(float value) {
        return LegacyOptions.linearCameraMovement ? value : value * value * Math.signum(value);
    }

    public static void simulateScreenKey(GuiScreen screen, int key) {
        try {
            ((GuiScreenAccessor) screen).legacy$keyTyped('\0', key);
        } catch (IOException exception) {
            Legacy4J.LOGGER.warn("Failed to simulate key {}", key, exception);
        }
    }

    private final class PlayerContext {
        final ScreenNavigation navigation = new ScreenNavigation(minecraft);
        final KeyboardOverlay keyboard = new KeyboardOverlay(minecraft);
        final Map<ControllerBinding, BindingState> bindings = new IdentityHashMap<>();
        final Set<KeyBinding> toggledKeys = Collections.newSetFromMap(new IdentityHashMap<>());
        String connectedName;
        long lastUpdateMillis;
        long lastDebugMillis;
        int inputTicks = 1;
        boolean controllerTheLastInput;
        boolean suppressUntilCentered;
        boolean suppressStart;
        boolean quickMoving;
    }
}
