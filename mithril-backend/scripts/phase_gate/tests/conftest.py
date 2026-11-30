def pytest_configure(config):
    config.addinivalue_line("markers", "slow: runs real campaigns with real processes and timeouts")
