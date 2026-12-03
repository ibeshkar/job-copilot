# BerthPlanner: scheduling ships at a container terminal

BerthPlanner was my main project at Hafenlogik Systems from 2016 to 2019. It decides which
ship gets which berth and which cranes, and re-plans when a ship is late.

## What I built
- The planning service in Node.js (TypeScript): a REST interface for the dispatchers' screen
  and a nightly job that proposes the plan for the next 72 hours.
- The data model in PostgreSQL: berths, cranes, shifts and tide windows, with constraints
  that make double bookings impossible.
- An import of ship arrival messages in the EDIFACT format, including a parser for the
  BAPLIE and COARRI message types.

## Quality
- Started with no tests at all. I introduced unit and integration tests with Jest and a
  rule that every bug fix comes with a test.
- Set up the first build server (Jenkins); before that, releases were built on a developer's
  laptop.

## Numbers
- Average waiting time of ships at the pilot terminal fell by 11% in the first year.
- Planning the next day took dispatchers 3 hours by hand and 20 minutes with BerthPlanner.

## What I learned
- Sitting next to the dispatchers for two weeks taught me more than any requirements
  document.
- An optimiser that people do not understand will be switched off. We added an explanation
  for every planning decision.

## Not part of my work
- The crane control software (written in C by a supplier) was a black box for us; we only
  called its interface.
- The mobile app for truck drivers was built by an agency in Kotlin and Swift.
