using StardewModdingAPI;
using StardewModdingAPI.Events;
using StardewValley;
using StardewValley.BellsAndWhistles;

namespace ModFactoryRuntime;

public sealed class RuntimeConfig
{
    public string Mode { get; set; } = "hud";
    public string PanelText { get; set; } = "";
    public string ToggleKey { get; set; } = "F8";
    public int ClockPercent { get; set; } = 100;
    public bool ShowOnLoad { get; set; }
    public string? ClockLocation { get; set; }
}

public sealed class ModEntry : Mod
{
    private RuntimeConfig config = new();
    private SButton toggle;
    private bool panelVisible;
    private bool recordingClock;
    private int previousTime;
    private int previousInterval;
    private double remainder;

    public override void Entry(IModHelper helper)
    {
        config = helper.ReadConfig<RuntimeConfig>();
        if (config.Mode == "hud")
        {
            toggle = Enum.TryParse(config.ToggleKey, out SButton button) ? button : SButton.F8;
            helper.Events.Input.ButtonPressed += TogglePanel;
            helper.Events.Display.RenderedHud += DrawPanel;
            helper.Events.GameLoop.SaveLoaded += (_, _) => panelVisible = config.ShowOnLoad;
            helper.Events.GameLoop.ReturnedToTitle += (_, _) => panelVisible = false;
            return;
        }

        if (config.Mode != "clock" || config.ClockPercent is < 50 or > 200)
        {
            Monitor.Log("Invalid ModFactory runtime configuration.", LogLevel.Error);
            return;
        }

        helper.Events.GameLoop.UpdateTicking += CaptureClock;
        helper.Events.GameLoop.UpdateTicked += ScaleClock;
        helper.Events.GameLoop.ReturnedToTitle += (_, _) => remainder = 0;
    }

    private void TogglePanel(object? sender, ButtonPressedEventArgs e)
    {
        if (!Context.IsWorldReady || !Context.IsPlayerFree || e.Button != toggle)
            return;

        Helper.Input.Suppress(e.Button);
        panelVisible = !panelVisible;
    }

    private void DrawPanel(object? sender, RenderedHudEventArgs e)
    {
        if (panelVisible && Context.IsWorldReady && Context.IsPlayerFree)
            SpriteText.drawString(e.SpriteBatch, config.PanelText, 24, 72);
    }

    private bool CanChangeClock()
    {
        return Context.IsWorldReady && Context.IsPlayerFree && !Context.IsMultiplayer
            && (config.ClockLocation is null || config.ClockLocation == Game1.currentLocation.Name);
    }

    private void CaptureClock(object? sender, UpdateTickingEventArgs e)
    {
        recordingClock = CanChangeClock();
        if (!recordingClock)
            return;

        previousTime = Game1.timeOfDay;
        previousInterval = Game1.gameTimeInterval;
    }

    private void ScaleClock(object? sender, UpdateTickedEventArgs e)
    {
        if (!recordingClock || !CanChangeClock() || Game1.timeOfDay != previousTime)
        {
            remainder = 0;
            return;
        }

        int vanillaInterval = Game1.gameTimeInterval;
        int elapsed = vanillaInterval - previousInterval;
        if (elapsed <= 0)
            return;

        double adjustment = elapsed * (config.ClockPercent - 100) / 100.0 + remainder;
        int wholeMilliseconds = (int)adjustment;
        remainder = adjustment - wholeMilliseconds;
        Game1.gameTimeInterval = Math.Max(0, vanillaInterval + wholeMilliseconds);
    }
}
