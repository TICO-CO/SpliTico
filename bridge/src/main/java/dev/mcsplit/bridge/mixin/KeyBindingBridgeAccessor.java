package dev.mcsplit.bridge.mixin;

import net.minecraft.client.settings.KeyBinding;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.gen.Accessor;

@Mixin(KeyBinding.class)
public interface KeyBindingBridgeAccessor {
    @Accessor("field_74513_e")
    boolean bridge$getPressed();

    @Accessor("field_74513_e")
    void bridge$setPressed(boolean pressed);

    @Accessor("field_151474_i")
    int bridge$getPressTime();

    @Accessor("field_151474_i")
    void bridge$setPressTime(int pressTime);
}
