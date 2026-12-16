import unittest
from unittest import mock

from app import weather


class WeatherTest(unittest.TestCase):
    def test_tides_go_through_the_client(self):
        with mock.patch("app.http_client.get", return_value={"high": "06:12"}) as get:
            self.assertEqual(weather.tides(), {"high": "06:12"})
        get.assert_called_once_with(weather.TIDES_URL)


if __name__ == "__main__":
    unittest.main()
