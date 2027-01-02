package dev.mcsplit.bridge.mixin;

import dev.mcsplit.bridge.BridgeController;
import dev.splitscreen.GamepadInput;
import net.minecraft.util.MovementInput;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

@Mixin(value = GamepadInput.class, priority = 1500)
public abstract class GamepadInputMixin extends MovementInput {
    @Inject(method = "func_78898_a", at = @At("HEAD"), cancellable = true)
    private void bridge$updatePlayerMoveState(CallbackInfo ci) {
        if (BridgeController.isBridgeActive()) {
            BridgeController.vanillaMovement((MovementInput) (Object) this);
            ci.cancel();
        }
    }

    @Inject(method = "isCrouching", at = @At("HEAD"), cancellable = true)
    private static void bridge$isCrouching(CallbackInfoReturnable<Boolean> cir) {
        if (BridgeController.isBridgeActive()) {
            cir.setReturnValue(BridgeController.gameplayKeyDown(
                    net.minecraft.client.Minecraft.getMinecraft().gameSettings.keyBindSneak));
        }
    }

    @Inject(method = "isSprinting", at = @At("HEAD"), cancellable = true)
    private static void bridge$isSprinting(CallbackInfoReturnable<Boolean> cir) {
        if (BridgeController.isBridgeActive()) {
            cir.setReturnValue(BridgeController.gameplayKeyDown(
                    net.minecraft.client.Minecraft.getMinecraft().gameSettings.keyBindSprint));
        }
    }
}
