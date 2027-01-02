package dev.mcsplit.bridge.mixin;

import dev.mcsplit.bridge.BridgeController;
import net.minecraft.client.renderer.EntityRenderer;
import org.lwjgl.input.Mouse;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Redirect;

@Mixin(value = EntityRenderer.class, priority = 1500)
public abstract class EntityRendererMixin {
    /**
     * Keep the cursor free while a split-screen world is active; never
     * re-capture it when the pointer leaves the window.
     */
    @Redirect(method = "func_181560_a", at = @At(value = "INVOKE",
              target = "Lorg/lwjgl/input/Mouse;setGrabbed(Z)V"))
    private void bridge$keepMouseFree(boolean grabbed) {
        if (BridgeController.isMouseBlocked()) {
            Mouse.setGrabbed(false);
        } else {
            Mouse.setGrabbed(grabbed);
        }
    }
}
