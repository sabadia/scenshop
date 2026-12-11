# Dart client smoke test

CI generates a Retrofit/Dio client from `openapi.json` and type-checks it, so an API change that a
Flutter client could not consume fails the pull request. Nothing here is published.

    make dart-client
