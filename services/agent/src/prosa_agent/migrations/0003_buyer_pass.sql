-- The signed-in Balaio buyer's support pass (Balaio ADR 0019), as the widget last sent it. It reads only
-- that buyer's newest orders and ends when they sign out on Balaio. NULL: the buyer is not signed in.
ALTER TABLE agent.conversations ADD COLUMN buyer_pass text;
