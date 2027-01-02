package dev.mcsplit.bridge.mixin;

import dev.mcsplit.bridge.BridgeController;
import net.minecraft.client.settings.KeyBinding;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Mixin(value = KeyBinding.class, priority = 1500)
public abstract class KeyBindingMixin {
    @Inject(method = "func_74510_a", at = @At("HEAD"), cancellable = true)
    private static void bridge$blockSetKeyBindState(int keyCode, boolean pressed, CallbackInfo ci) {
        if (BridgeController.isKeyboardBlocked()) ci.cancel();
    }

    @Inject(method = "func_74507_a", at = @At("HEAD"), cancellable = true)
    private static void bridge$blockKeyTick(int keyCode, CallbackInfo ci) {
        if (BridgeController.isKeyboardBlocked()) ci.cancel();
    }

    @Inject(method = "func_186704_a", at = @At("HEAD"), cancellable = true)
    private static void bridge$blockUpdateKeyBindState(CallbackInfo ci) {
        if (BridgeController.isKeyboardBlocked()) ci.cancel();
    }
}
