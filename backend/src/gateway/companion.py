"""Client for the vision, guard, search and video nodes on drone-vm."""
import asyncio
import time

import httpx

VM = 'http://192.168.64.3'


class CompanionClient:

    def __init__(self, base_url=None, *, pad_url=f'{VM}:8091', car_url=f'{VM}:8092', guard_url=f'{VM}:8093',
                 search_url=f'{VM}:8094', video_url=f'{VM}:8095', max_age_ms=3000, poll=0.25):
        self.base_url = base_url or f'{VM}:8090'
        self.pad_url = pad_url
        self.car_url = car_url
        self.guard_url = guard_url
        self.search_url = search_url
        self.video_url = video_url
        self.max_age_ms = max_age_ms
        self.poll = poll
        # The VM is next door: never go through a proxy set on this Mac.
        self.http = httpx.AsyncClient(trust_env=False, timeout=None)

    async def close(self):
        await self.http.aclose()

    async def _call(self, method, base_url, path, timeout, body=None):
        try:
            async with asyncio.timeout(timeout):
                res = await self.http.request(method, f'{base_url}{path}', json=body)
        except (httpx.HTTPError, TimeoutError):
            raise RuntimeError(f'Companion computer not reachable at {base_url}') from None
        data = res.json()
        if res.is_error:
            raise RuntimeError(data.get('error') or f'Companion replied {res.status_code}')
        return data

    def _get(self, base_url, path):
        return self._call('GET', base_url, path, 2)

    def _post(self, base_url, path, body=None):
        return self._call('POST', base_url, path, 5, body or {})

    async def _wait_for(self, what, base_url, path, refuse, timeout):
        """Poll a result until `refuse` gives no reason against it. Raises with the last reason."""
        end = time.monotonic() + timeout
        while True:
            try:
                report = await self._get(base_url, path)
                if report['age_ms'] > self.max_age_ms:
                    reason = 'camera frames have stopped'
                else:
                    reason = refuse(report)
                    if reason is None:
                        return report
            except Exception as error:
                reason = str(error)
            await asyncio.sleep(self.poll)
            if time.monotonic() >= end:
                raise RuntimeError(f'{what}: {reason}')

    # --- What the camera nodes see ----------------------------------------------------------
    def measure(self, timeout=15.0):
        """Wait for a fresh, stable measurement."""
        return self._wait_for(
            'Measurement failed', self.base_url, '/measurement',
            lambda m: None if m.get('stable') else m.get('reason') or 'the estimate has not settled', timeout)

    def find_pad(self, timeout=10.0):
        """Wait until the landing pad is in the downward camera's view."""
        return self._wait_for(
            'Cannot land on the pad', self.pad_url, '/pad',
            lambda p: None if p.get('detected') else 'no landing pad in view', timeout)

    def car(self):
        """Latest report from the car tracker: where the red car is, if seen."""
        return self._get(self.car_url, '/car')

    def guard(self):
        """The obstacle guard's state: clear or blocked, the nearest return ahead, the last stop."""
        return self._get(self.guard_url, '/guard')

    def video_offer(self, offer):
        """Hand the browser's WebRTC offer to the drone's video node; answers with its answer."""
        return self._post(self.video_url, '/video/offer', offer)

    # --- Area search ------------------------------------------------------------------------
    def start_search(self, params):
        return self._post(self.search_url, '/search/start', params)

    def stop_search(self):
        return self._post(self.search_url, '/search/stop')

    def search_status(self):
        return self._get(self.search_url, '/search')

    async def end_sweep(self):
        """End a sweep, if one is being flown, without the hover it normally ends in. True if there was one."""
        if (await self.search_status())['state'] != 'searching':
            return False
        await self._post(self.search_url, '/search/stop', {'hold': False})
        return True

    async def search_candidates(self):
        return (await self._get(self.search_url, '/candidates'))['candidates']

    def candidate_frame(self, id):
        """A candidate's best frame, with the candidate marked, as JPEG bytes."""
        return self._picture(id, '.jpg')

    def candidate_crop(self, id):
        """The same moment cut out around the candidate, with nothing drawn on it."""
        return self._picture(id, '/crop.jpg')

    async def _picture(self, id, kind):
        async with asyncio.timeout(3):
            res = await self.http.get(f'{self.search_url}/candidates/{int(id)}{kind}')
        if res.is_error:
            raise RuntimeError(f'No frame for candidate {id}')
        return res.content
