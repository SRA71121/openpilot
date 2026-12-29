using Cxx = import "./include/c++.capnp";
$Cxx.namespace("cereal");

@0xb526ba661d550a59;

# custom.capnp: a home for empty structs reserved for custom forks
# These structs are guaranteed to remain reserved and empty in mainline
# cereal, so use these if you want custom events in your fork.

# you can rename the struct, but don't change the identifier
struct FrogPilotCarControl @0x81c2f05a394cf4af {
  alwaysOnLateral @0 :Bool;
  speedLimitChanged @1 :Bool;

  # Smart Eco fork: Lane Hold / Turn Lane Hold, logged every frame so the drive log shows where the car was held
  laneHoldState @2 :UInt8;        # 0 none, 1 Lane Hold arming, 2 Lane Hold holding, 3 Turn Lane Hold holding, 4 Line Gap Hold
  laneHoldOffset @3 :Float32;     # held spot, m, + = left of the lane center (the stand-in lane's center for Turn Lane Hold)
  laneHoldTimeLeft @4 :Float32;   # s: until it engages (arming) or until it eases back (holding); 0 for Turn Lane Hold
  laneHoldSteadyLine @5 :UInt8;   # Turn Lane Hold only: the line it built the stand-in lane on, 1 left, 2 right
  laneHoldLaneWidth @6 :Float32;  # Turn Lane Hold / Line Gap Hold: stand-in lane width, m
  laneHoldGapLeftLine @7 :Float32;  # Line Gap Hold only: stand-in left line, m from the car (+ = right); right = left + width
  nightSteering @8 :Float32;      # Night Steering: 0 day numbers .. 1 night numbers
}

struct FrogPilotDeviceState @0xaedffd8f31e7b55d {
  freeSpace @0 :Int16;
  usedSpace @1 :Int16;
}

struct FrogPilotNavigation @0xf35cc4560bbf6ec2 {
  approachingIntersection @0 :Bool;
  approachingTurn @1 :Bool;
}

struct FrogPilotPlan @0xda96579883444c35 {
  adjustedCruise @0 :Float64;
  conditionalExperimental @1 :Bool;
  desiredFollowDistance @2 :Int16;
  laneWidthLeft @3 :Float32;
  laneWidthRight @4 :Float32;
  redLight @5 :Bool;
  safeObstacleDistance @6 :Int16;
  safeObstacleDistanceStock @7 :Int16;
  slcOverridden @8 :Bool;
  slcOverriddenSpeed @9 :Float64;
  slcSpeedLimit @10 :Float64;
  slcSpeedLimitOffset @11 :Float32;
  stoppedEquivalenceFactor @12 :Int16;
  unconfirmedSlcSpeedLimit @13 :Float64;
  vtscControllingCurve @14 :Bool;
}

struct SmartEcoState @0x80ae746ee2596b11 {
  # Smart Eco Cruise monitoring output (no actuation)
  enabled @0 :Bool;
  profileIdx @1 :UInt8;
  profileMinKw @2 :Float32;
  profileTargetKw @3 :Float32;    # band ceiling for the current profile
  targetKw @4 :Float32;           # rate-limited ceiling actually in use
  vEgo @5 :Float32;
  estimatedKw @6 :Float32;
  measuredKw @7 :Float32;
  measuredAvailable @8 :Bool;
  measuredSign @9 :Int8;          # 0 = still learning
  hvVoltage @10 :Float32;
  hvCurrent @11 :Float32;
  powerKw @12 :Float32;           # measured if available, else estimated
  roadLoadKw @13 :Float32;
  gradePct @14 :Float32;
  overTarget @15 :Bool;
  driverOnAccelerator @16 :Bool;
  driverOverride @17 :Bool;       # driver pushing past the eco ceiling
  longActive @18 :Bool;
  recommendedMaxAccel @19 :Float32;
  tripEnergyKwh @20 :Float32;
  tripExcessKwh @21 :Float32;     # energy used above the eco ceiling
  tripDistanceKm @22 :Float32;
  tripOverTargetS @23 :Float32;
  ecoScore @24 :Float32;           # 0-10, smoothed, -1 when not moving yet
  ecoTripScore @25 :Float32;       # time-weighted trip average, -1 if not enough data
  paceMiPerKwh @26 :Float32;       # last few minutes, driving energy only; 0 if unknown
  paceRangeMi @27 :Float32;        # full-pack range at that pace; 0 if unknown
  driveKw @28 :Float32;            # propulsion power (no heater)
  regenFrac @29 :Float32;          # regen braking force, 0-1 of REGEN_FULL_N (from motor torque); 0 if unknown
  brakePressure @30 :Float32;      # driver's hydraulic brake pressure (raw, 0 = friction brakes not working)
  regenLimited @31 :UInt8;         # regen held low while the driver asks for more: 0 no, 1 battery full, 2 battery cold
  wheelKw @32 :Float32;            # motor torque x speed: power at the wheels (regen negative); -999 if unknown
  batteryPct @33 :Float32;         # big battery charge, 0-100: the car's own number at the start, counted from there; -1 if unknown
  milesLeft @34 :Float32;          # at the last ~30 miles' real mi/kWh; -1 if unknown
  climateMode @35 :UInt8;          # power the motor doesn't explain: 0 none or can't tell, 1 heater, 2 A/C
  climateLevel @36 :Float32;       # how hard it's working, 0-1
}

struct CustomReserved5 @0xa5cd762cd951a455 {
}

struct CustomReserved6 @0xf98d843bfd7004a3 {
}

struct CustomReserved7 @0xb86e6369214c01c8 {
}

struct CustomReserved8 @0xf416ec09499d9d19 {
}

struct CustomReserved9 @0xa1680744031fdb2d {
}
