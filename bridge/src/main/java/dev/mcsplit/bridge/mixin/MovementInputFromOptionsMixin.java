package dev.mcsplit.bridge.mixin;

import dev.mcsplit.bridge.BridgeController;
import net.minecraft.util.MovementInput;
import net.minecraft.util.MovementInputFromOptions;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Mixin(value = MovementInputFromOptions.class, priority = 1500)
public abstract class MovementInputFromOptionsMixin extends MovementInput {
    @Inject(method = "func_78898_a", at = @At("HEAD"), cancellable = true)
    private void bridge$controllerOnlyMovement(CallbackInfo ci) {
        if (BridgeController.isBridgeActive()) {
            BridgeController.vanillaMovement((MovementInput) (Object) this);
            ci.cancel();
        }
    }
}
