package dev.mcsplit.bridge.mixin;

import dev.mcsplit.bridge.BridgeController;
import dev.splitscreen.WheelKeys;
import net.minecraft.client.settings.KeyBinding;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/**
 * Splitscreen Co-op's KeyBindingMixin asks WheelKeys first for every
 * isKeyDown/isPressed query. Feeding Legacy4J's per-player key state through
 * this hook makes Splitscreen's secondary-player key handling return the
 * bridge's state instead of its own unused gamepad bindings.
 */
@Mixin(value = WheelKeys.class, priority = 2000)
public abstract class WheelKeysMixin {
    @Inject(method = "isDown", at = @At("HEAD"), cancellable = true)
    private static void bridge$isDown(KeyBinding mapping, CallbackInfoReturnable<Boolean> cir) {
        if (BridgeController.isBridgeActive()) {
            cir.setReturnValue(((KeyBindingBridgeAccessor) mapping).bridge$getPressed());
        }
    }

    @Inject(method = "consumeClick", at = @At("HEAD"), cancellable = true)
    private static void bridge$consumeClick(KeyBinding mapping, CallbackInfoReturnable<Boolean> cir) {
        if (BridgeController.isBridgeActive()) {
            KeyBindingBridgeAccessor accessor = (KeyBindingBridgeAccessor) mapping;
            int pressTime = accessor.bridge$getPressTime();
            if (pressTime > 0) {
                accessor.bridge$setPressTime(pressTime - 1);
                cir.setReturnValue(true);
            } else {
                cir.setReturnValue(false);
            }
        }
    }
}
