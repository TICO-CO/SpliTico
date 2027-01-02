package dev.mcsplit.bridge.mixin;

import dev.mcsplit.bridge.BridgeController;
import net.minecraft.client.Minecraft;
import org.lwjgl.input.Keyboard;
import org.lwjgl.input.Mouse;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.Redirect;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Mixin(value = Minecraft.class, priority = 1500)
public abstract class MinecraftInputMixin {
    /**
     * Let vanilla drain LWJGL key events (so raw Keyboard.isKeyDown() keeps
     * working for the screen assigned to keyboard), but suppress all vanilla
     * keyboard actions. Keyboard only reaches a screen through the bridge's
     * standardized device input state.
     */
    @Inject(method = "func_152348_aa", at = @At("HEAD"), cancellable = true)
    private void bridge$blockKeyboardDispatch(CallbackInfo ci) {
        if (BridgeController.isKeyboardBlocked()) ci.cancel();
    }

    @Redirect(method = "func_184118_az", at = @At(value = "INVOKE",
              target = "Lorg/lwjgl/input/Keyboard;getEventKeyState()Z"))
    private boolean bridge$blockKeyboardState() {
        return !BridgeController.isKeyboardBlocked() && Keyboard.getEventKeyState();
    }

    /**
     * Mouse is never an in-game input device in split-screen. Keep the cursor
     * free and drain its event queue so vanilla clicks, wheel and focus
     * grabbing cannot act on any player or screen.
     */
    @Inject(method = "func_184124_aB", at = @At("HEAD"), cancellable = true)
    private void bridge$blockMouseInput(CallbackInfo ci) {
        if (BridgeController.isMouseBlocked()) {
            while (Mouse.next()) {
                // Drain queued mouse events without letting vanilla act on them.
            }
            Mouse.setGrabbed(false);
            ci.cancel();
        }
    }
}
