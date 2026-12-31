package dev.mcsplit.bridge.mixin;

import dev.mcsplit.bridge.BridgeController;
import dev.splitscreen.GamepadCursor;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.GuiScreen;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Mixin(value = GamepadCursor.class, priority = 1500)
public abstract class GamepadCursorMixin {
    @Inject(method = "frame", at = @At("HEAD"), cancellable = true)
    private static void bridge$frame(Minecraft mc, float seconds, CallbackInfo ci) {
        if (BridgeController.isBridgeActive()) {
            ci.cancel();
        }
    }

    @Inject(method = "tick", at = @At("HEAD"), cancellable = true)
    private static void bridge$tick(Minecraft mc, GuiScreen screen, CallbackInfo ci) {
        if (BridgeController.isBridgeActive()) {
            ci.cancel();
        }
    }
}
