package dev.mcsplit.bridge.mixin;

import dev.mcsplit.bridge.BridgeController;
import net.minecraft.client.settings.KeyBinding;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/**
 * Higher priority than Splitscreen Co-op's KeyBindingMixin: while the bridge is
 * active, Legacy4J's per-player key states (pressed/pressTime) are authoritative.
 */
@Mixin(value = KeyBinding.class, priority = 2000)
public abstract class KeyBindingMixin {
    @Inject(method = "func_151470_d", at = @At("HEAD"), cancellable = true)
    private void bridge$isKeyDown(CallbackInfoReturnable<Boolean> cir) {
        if (BridgeController.isBridgeActive()) {
            cir.setReturnValue(((KeyBindingBridgeAccessor) (Object) this).bridge$getPressed());
        }
    }

    @Inject(method = "func_151468_f", at = @At("HEAD"), cancellable = true)
    private void bridge$isPressed(CallbackInfoReturnable<Boolean> cir) {
        if (BridgeController.isBridgeActive()) {
            KeyBindingBridgeAccessor accessor = (KeyBindingBridgeAccessor) (Object) this;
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
