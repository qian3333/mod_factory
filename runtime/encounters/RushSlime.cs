using Microsoft.Xna.Framework;
using StardewValley;
using StardewValley.Monsters;

namespace ModFactoryEncounters;

public sealed class RushProfile
{
    public int Sight { get; set; } = 6;
    public int WindupMs { get; set; } = 700;
    public int RushMs { get; set; } = 450;
    public int CooldownMs { get; set; } = 1200;
}

// FTM constructs the monster at its configured tile and applies health, damage and loot.
public sealed class RushSlime : GreenSlime
{
    internal const string ProfilesAsset = "Mods/ModFactory.Encounters/Profiles";
    private enum Phase { Patrol, Chase, Windup, Rush, Cooldown }
    private Phase phase;
    private double remaining;
    private RushProfile? profile;
    private Vector2 direction = Vector2.UnitX;
    private Vector2 origin;
    private int patrolSign = 1;

    public RushSlime() { }
    public RushSlime(Vector2 position) : base(position) { }

    public override void updateMovement(GameLocation location, GameTime time)
    {
        // Preserve knockback. The encounter state machine controls all deliberate movement.
        if (xVelocity != 0 || yVelocity != 0)
            MovePosition(time, Game1.viewport, location);
    }

    public override void behaviorAtGameTick(GameTime time)
    {
        if (!Game1.IsMasterGame || Health <= 0 || currentLocation is null)
            return;
        if (profile is null)
        {
            origin = Position;
            string key = $"{currentLocation.Name}:{(int)origin.X / Game1.tileSize}:{(int)origin.Y / Game1.tileSize}";
            var profiles = Game1.content.Load<Dictionary<string, RushProfile>>(ProfilesAsset);
            profile = profiles.GetValueOrDefault(key) ?? new RushProfile();
        }
        Farmer? closest = null;
        float range = Math.Clamp(profile.Sight, 1, 16) * Game1.tileSize;
        float distance = range * range;
        foreach (Farmer farmer in Game1.getAllFarmers())
        {
            if (farmer.currentLocation != currentLocation || farmer.health <= 0)
                continue;
            float candidate = Vector2.DistanceSquared(Position, farmer.Position);
            if (candidate <= distance)
            {
                distance = candidate;
                closest = farmer;
            }
        }
        float seconds = (float)Math.Min(time.ElapsedGameTime.TotalSeconds, 0.1);
        remaining -= time.ElapsedGameTime.TotalMilliseconds;
        switch (phase)
        {
            case Phase.Patrol:
                if (closest != null)
                    phase = Phase.Chase;
                else if ((Position.X - origin.X) * patrolSign >= 2 * Game1.tileSize
                    || !Walk(Vector2.UnitX * patrolSign, 45 * seconds))
                    patrolSign = -patrolSign;
                break;
            case Phase.Chase:
                if (closest is null)
                {
                    phase = Phase.Patrol;
                    break;
                }
                Vector2 towards = closest.Position - Position;
                if (towards.LengthSquared() > 0)
                    direction = Vector2.Normalize(towards);
                if (distance <= 4 * Game1.tileSize * Game1.tileSize)
                {
                    phase = Phase.Windup;
                    remaining = profile.WindupMs;
                    currentLocation.playSound("slimeHit");
                }
                else
                    Walk(direction, 95 * seconds);
                break;
            case Phase.Windup:
                if (remaining <= 0)
                {
                    phase = Phase.Rush;
                    remaining = profile.RushMs;
                }
                break;
            case Phase.Rush:
                if (remaining <= 0 || !Walk(direction, 400 * seconds))
                {
                    phase = Phase.Cooldown;
                    remaining = profile.CooldownMs;
                }
                break;
            case Phase.Cooldown:
                if (remaining <= 0)
                    phase = Phase.Patrol;
                break;
        }
    }

    private bool Walk(Vector2 heading, float pixels)
    {
        while (pixels > 0)
        {
            float step = Math.Min(pixels, 4);
            Vector2 next = Position + heading * step;
            var bounds = GetBoundingBox();
            bounds.Offset((int)next.X - (int)Position.X, (int)next.Y - (int)Position.Y);
            if (currentLocation.isCollidingPosition(bounds, Game1.viewport, false, DamageToFarmer, false, this))
                return false;
            Position = next;
            pixels -= step;
        }
        return true;
    }
}
