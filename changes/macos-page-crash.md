### Tests

- **A browser test whose page crashes in Safari's engine on macOS runs once more.** WebKit now and then crashes in code that it compiled itself while it runs Python in the tab. The warnings at the end of the run name the test. Every other failure, and a second crash, still fails at once.
