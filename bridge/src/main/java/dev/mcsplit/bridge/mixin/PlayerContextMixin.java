package dev.mcsplit.bridge.mixin;

import dev.mcsplit.bridge.BridgeController;
import dev.splitscreen.PlayerContext;
import dev.splitscreen.Splitscreen;
import net.minecraft.client.Minecraft;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Mixin(value = PlayerContext.class, priority = 1500)
public abstract class PlayerContextMixin {
    @Inject(method = "save", at = @At("HEAD"))
    private void bridge$save(Minecraft mc, CallbackInfo ci) {
        BridgeController.saveKeyState(((PlayerContext) (Object) this).index, mc);
    }

    @Inject(method = "load", at = @At("TAIL"))
    private void bridge$load(Minecraft mc, CallbackInfo ci) {
        BridgeController.enterContext(((PlayerContext) (Object) this).index, mc);
        if (Splitscreen.isActive() && mc.player != null && mc.currentScreen == null) {
            // Secondary players never get vanilla's setIngameFocus after joining,
            // which vanilla's held-attack block breaking requires.
            mc.inGameHasFocus = true;
        }
    }
}
