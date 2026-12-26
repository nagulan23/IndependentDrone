import test from 'node:test';
import assert from 'node:assert/strict';
import mavlink from 'node-mavlink';
import { DroneController } from './mavsdk.js';

const { MavLinkProtocolV2, common } = mavlink;

/** A connected controller whose arm command gets the given replies in order. */
function controller(replies) {
  const drone = new DroneController();
  drone.lastHeartbeatAt = Date.now();
  drone.amslMeters = 488;
  drone.calls = 0;
  drone._command = async () => {
    const reply = replies[Math.min(drone.calls++, replies.length - 1)];
    if (reply === 'ACCEPTED') drone.telemetryData.isArmed = true;
    return reply;
  };
  return drone;
}

test('arming retries while PX4 is still finishing its checks', async () => {
  const drone = controller(['TEMPORARILY_REJECTED', 'TEMPORARILY_REJECTED', 'ACCEPTED']);
  assert.deepEqual(await drone.arm({ retryMs: 1000, pollMs: 1 }), { status: 'ARMED' });
  assert.equal(drone.calls, 3);
});

test('arming gives up when PX4 keeps refusing', () => assert.rejects(
  controller(['TEMPORARILY_REJECTED']).arm({ retryMs: 20, pollMs: 1 }), /Arming refused: TEMPORARILY_REJECTED/));

test('a final refusal is not retried', async () => {
  const drone = controller(['DENIED', 'ACCEPTED']);
  await assert.rejects(drone.arm({ retryMs: 1000, pollMs: 1 }), /Arming refused: DENIED/);
  assert.equal(drone.calls, 1);
});

test('fly-to puts the target latitude, longitude and altitude on the wire', async () => {
  const drone = controller(['ACCEPTED']);
  drone.homeAmslMeters = 488;
  drone.telemetryData.isArmed = true;
  drone.remote = { address: '127.0.0.1', port: 1 };
  let sent;
  drone._send = async (msg) => { sent = msg; };
  await drone.flyToLocation(47.3980608, 8.5460305, 5);
  // Encode and decode as PX4 would receive it, so a misnamed field cannot pass.
  const protocol = new MavLinkProtocolV2();
  const wire = protocol.serialize(sent, 0);
  const received = protocol.data(wire.subarray(10, wire.length - 2), common.CommandInt);
  assert.equal(received._param5, 473980608);
  assert.equal(received._param6, 85460305);
  assert.equal(received._param7, 493);
});
