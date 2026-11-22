import { DroneController } from './mavsdk.js';

async function runAutomatedTest() {
  const vmIp = process.env.VM_IP || '127.0.0.1';
  const systemAddress = `udp://${vmIp}:14540`;
  
  console.log(`==================================================`);
  console.log(` AUTOMATED MAVSDK DRONE TEST`);
  console.log(` Target System Address: ${systemAddress}`);
  console.log(`==================================================`);

  const drone = new DroneController(systemAddress);

  console.log('[1/4] Connecting to PX4 SITL...');
  const connected = await drone.connect();
  
  if (!connected) {
    console.error('Failed to connect to PX4 SITL over MAVLink UDP.');
    process.exit(1);
  }

  // Wait 3 seconds for telemetry stream to establish
  await new Promise((resolve) => setTimeout(resolve, 3000));

  console.log('[2/4] Initial Telemetry Snapshot:', drone.getTelemetry());

  console.log('[3/4] Sending Automated Takeoff Command (5m)...');
  try {
    const takeoffRes = await drone.takeoff(5.0);
    console.log('Takeoff Response:', takeoffRes);

    // Monitor altitude for 10 seconds
    for (let i = 1; i <= 10; i++) {
      await new Promise((resolve) => setTimeout(resolve, 1000));
      const tel = drone.getTelemetry();
      console.log(`[Telemetry T+${i}s] Alt: ${tel.relativeAltitudeMeters.toFixed(2)}m | Armed: ${tel.isArmed} | Mode: ${tel.flightMode}`);
    }

    console.log('[4/4] Sending Automated Landing Command...');
    const landRes = await drone.land();
    console.log('Landing Response:', landRes);

    console.log('==================================================');
    console.log(' AUTOMATED TEST COMPLETED SUCCESSFULLY');
    console.log('==================================================');
  } catch (err) {
    console.error('Execution Error:', err.message);
  }
}

runAutomatedTest();
