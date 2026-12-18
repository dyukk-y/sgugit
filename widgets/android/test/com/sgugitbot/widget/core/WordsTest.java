package com.sgugitbot.widget.core;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

public class WordsTest {
    @Test
    public void plurals() {
        assertEquals("1 пара", Words.pairs(1));
        assertEquals("2 пары", Words.pairs(2));
        assertEquals("5 пар", Words.pairs(5));
        assertEquals("11 пар", Words.pairs(11));
        assertEquals("21 пара", Words.pairs(21));
        assertEquals("22 пары", Words.pairs(22));
    }

    @Test
    public void countdown() {
        assertEquals("45:00", Words.countdown(45 * 60_000L));
        assertEquals("1:05:00", Words.countdown(65 * 60_000L));
    }
}
