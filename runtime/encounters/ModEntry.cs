using StardewModdingAPI;
using StardewModdingAPI.Events;

namespace ModFactoryEncounters;

public sealed class ModEntry : Mod
{
    public override void Entry(IModHelper helper)
    {
        helper.Events.Content.AssetRequested += (_, e) =>
        {
            if (e.NameWithoutLocale.IsEquivalentTo(RushSlime.ProfilesAsset))
                e.LoadFrom(() => new Dictionary<string, RushProfile>(), AssetLoadPriority.Exclusive);
        };
    }
}
